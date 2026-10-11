"""Identity command-line operations.

python -m app.identity.cli bootstrap-admin --email EMAIL --display-name NAME
    Creates the first system administrator. The password is read from
    RESEARCHMAP_BOOTSTRAP_PASSWORD (never from arguments or shell history).
    Refused once any active system administrator exists.

python -m app.identity.cli seed-demo
    Creates demo organization units and users. Refused unless
    RESEARCHMAP_ENV is explicitly development or test.
"""

import argparse
import json
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from uuid import UUID, uuid4

from sqlalchemy import Connection, select

from app.governance_audit.public import record_audit
from app.identity.admin import ADMIN_ROLE, AdminRuleError, grant_role, set_researcher_profile
from app.identity.passwords import hash_password, password_problems
from app.identity.policy import ScopeGrant, ScopeLevel
from app.identity.service import Principal, RoleAssignment, normalize_email
from app.identity.tables import roles, user_roles, users
from app.organization.public import (
    create_academic_period,
    create_department,
    create_faculty,
    create_semester,
    find_academic_period_id,
    find_department_id,
    find_faculty_id,
    list_semesters,
)
from app.system.database import create_database_engine
from app.system.devtools import GuardRefused, ensure_non_production
from app.system.settings import RuntimeSettings

REFUSED_EXIT_CODE = 2
DEMO_PASSWORD_VARIABLE = "RESEARCHMAP_DEMO_PASSWORD"
DEFAULT_DEMO_PASSWORD = "researchmap-demo-only"


def _system_actor(user_id: UUID) -> Principal:
    """An internal actor for audited bootstrap operations performed by the CLI."""
    return Principal(
        user_id=user_id,
        email="",
        display_name="",
        session_id=uuid4(),
        csrf_token="",
        password_change_required=False,
        active_role=RoleAssignment(
            id=uuid4(),
            role_code=ADMIN_ROLE,
            role_name="System Administrator",
            scope=ScopeGrant(ScopeLevel.INSTITUTION),
            starts_at=datetime.now(UTC),
            ends_at=None,
        ),
    )


def _insert_user(
    connection: Connection,
    *,
    email: str,
    display_name: str,
    password: str,
    status: str,
    change_required: bool,
    now: datetime,
) -> UUID:
    user_id = uuid4()
    connection.execute(
        users.insert().values(
            id=user_id,
            email=normalize_email(email),
            display_name=display_name,
            status=status,
            password_hash=hash_password(password),
            password_change_required=change_required,
            failed_sign_in_count=0,
            created_at=now,
            updated_at=now,
        )
    )
    return user_id


def _admin_exists(connection: Connection) -> bool:
    return (
        connection.execute(
            select(user_roles.c.id)
            .join(roles, roles.c.id == user_roles.c.role_id)
            .join(users, users.c.id == user_roles.c.user_id)
            .where(
                roles.c.code == ADMIN_ROLE,
                user_roles.c.revoked_at.is_(None),
                users.c.status == "active",
            )
            .limit(1)
        ).first()
        is not None
    )


def bootstrap_admin(
    connection: Connection, *, email: str, display_name: str, password: str, now: datetime
) -> UUID:
    if _admin_exists(connection):
        raise GuardRefused("bootstrap-admin is refused: a system administrator already exists")
    problems = password_problems(password)
    if problems:
        raise GuardRefused("bootstrap-admin is refused: password " + "; ".join(problems))
    user_id = _insert_user(
        connection,
        email=email,
        display_name=display_name,
        password=password,
        status="active",
        change_required=False,
        now=now,
    )
    grant_role(
        connection,
        _system_actor(user_id),
        user_id,
        role_code=ADMIN_ROLE,
        faculty_id=None,
        department_id=None,
        starts_at=None,
        ends_at=None,
        now=now,
    )
    record_audit(
        connection,
        action="identity.administrator_bootstrapped",
        resource_type="user",
        resource_id=user_id,
        actor_user_id=None,
        actor_role=None,
        occurred_at=now,
        details={"email": normalize_email(email)},
    )
    return user_id


def seed_demo(connection: Connection, *, password: str, now: datetime) -> dict[str, str]:
    """Idempotently create a small demo institution. Returns email -> role summary."""
    faculty_id = find_faculty_id(connection, "SCI") or (
        create_faculty(connection, code="SCI", name="Faculty of Science", now=now).id
    )
    department_ids: dict[str, UUID] = {}
    for code, name in (("CS", "Computer Science"), ("MATH", "Mathematics")):
        department_ids[code] = find_department_id(connection, faculty_id, code) or (
            create_department(connection, faculty_id=faculty_id, code=code, name=name, now=now).id
        )
    # The academic year containing now, September to August, with its three semesters
    # covering it end to end (RM-105), so a demo always has a semester to choose.
    first = now.year if now.month >= 9 else now.year - 1
    code = f"{first}-{(first + 1) % 100:02d}"
    period_id = find_academic_period_id(connection, code) or (
        create_academic_period(
            connection,
            code=code,
            name=f"Academic year {first}/{(first + 1) % 100:02d}",
            starts_on=date(first, 9, 1),
            ends_on=date(first + 1, 8, 31),
            now=now,
        ).id
    )
    if not list_semesters(connection, academic_period_id=period_id):
        for term, starts_on, ends_on in (
            ("FALL", date(first, 9, 1), date(first, 12, 31)),
            ("SPRING", date(first + 1, 1, 1), date(first + 1, 5, 31)),
            ("SUMMER", date(first + 1, 6, 1), date(first + 1, 8, 31)),
        ):
            create_semester(
                connection,
                academic_period_id=period_id,
                term=term,
                starts_on=starts_on,
                ends_on=ends_on,
                now=now,
            )

    people: tuple[tuple[str, str, str, list[tuple[str, str | None]], str | None], ...] = (
        ("admin@researchmap.test", "Ada Admin", "active", [(ADMIN_ROLE, None)], None),
        (
            "coordinator@researchmap.test",
            "Cora Coordinator",
            "active",
            [("department_coordinator", "CS")],
            None,
        ),
        (
            "researcher@researchmap.test",
            "Rui Researcher",
            "active",
            [("researcher", "CS"), ("supervisor", "CS")],
            "CS",
        ),
        ("mathematician@researchmap.test", "Mia Math", "active", [("researcher", "MATH")], "MATH"),
        ("inactive@researchmap.test", "Ian Inactive", "inactive", [("researcher", "CS")], "CS"),
    )
    created: dict[str, str] = {}
    admin_id: UUID | None = None
    for email, name, status, grants, profile_department in people:
        existing = connection.execute(
            select(users.c.id).where(users.c.email == email)
        ).scalar_one_or_none()
        if existing is not None:
            admin_id = admin_id or (existing if grants[0][0] == ADMIN_ROLE else None)
            continue
        user_id = _insert_user(
            connection,
            email=email,
            display_name=name,
            password=password,
            status=status,
            change_required=False,
            now=now,
        )
        actor = _system_actor(admin_id or user_id)
        admin_id = admin_id or (user_id if grants[0][0] == ADMIN_ROLE else None)
        for role_code, department_code in grants:
            grant_role(
                connection,
                actor,
                user_id,
                role_code=role_code,
                faculty_id=None,
                department_id=None if department_code is None else department_ids[department_code],
                starts_at=None,
                ends_at=None,
                now=now,
            )
        if profile_department is not None:
            set_researcher_profile(
                connection,
                actor,
                user_id,
                department_id=department_ids[profile_department],
                researcher_type="faculty_researcher",
                institutional_identifier=None,
                orcid=None,
                profile_visibility="internal",
                now=now,
            )
        created[email] = ", ".join(code for code, _ in grants)
    return created


def run(argv: Sequence[str], environ: Mapping[str, str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.identity.cli")
    commands = parser.add_subparsers(dest="command", required=True)
    bootstrap = commands.add_parser("bootstrap-admin")
    bootstrap.add_argument("--email", required=True)
    bootstrap.add_argument("--display-name", required=True)
    commands.add_parser("seed-demo")
    arguments = parser.parse_args(argv)

    try:
        if arguments.command == "seed-demo":
            ensure_non_production(environ, "seed-demo")
        password = (
            environ.get("RESEARCHMAP_BOOTSTRAP_PASSWORD", "")
            if arguments.command == "bootstrap-admin"
            else environ.get(DEMO_PASSWORD_VARIABLE, DEFAULT_DEMO_PASSWORD)
        )
        settings = RuntimeSettings.from_environment(environ)
        engine = create_database_engine(settings.database_url)
        try:
            with engine.begin() as connection:
                now = datetime.now(UTC)
                if arguments.command == "bootstrap-admin":
                    user_id = bootstrap_admin(
                        connection,
                        email=arguments.email,
                        display_name=arguments.display_name,
                        password=password,
                        now=now,
                    )
                    print(json.dumps({"administrator_id": str(user_id)}))
                else:
                    print(
                        json.dumps({"created": seed_demo(connection, password=password, now=now)})
                    )
        finally:
            engine.dispose()
    except (GuardRefused, AdminRuleError) as refusal:
        print(str(refusal), file=sys.stderr)
        return REFUSED_EXIT_CODE
    return 0


def main() -> None:
    sys.exit(run(sys.argv[1:], os.environ))


if __name__ == "__main__":
    main()
