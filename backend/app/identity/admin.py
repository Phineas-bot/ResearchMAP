"""Privileged identity administration. Every change is audited in its transaction."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, func, select, update
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import record_audit
from app.identity.agents import revoke_user_agent_connections
from app.identity.passwords import hash_password, password_problems
from app.identity.policy import ROLE_DEFINITIONS, scope_matches_role
from app.identity.service import (
    Principal,
    RoleAssignment,
    normalize_email,
    revoke_user_sessions,
    valid_assignments,
)
from app.identity.tables import (
    auth_sessions,
    email_sign_in_codes,
    researcher_profiles,
    roles,
    user_roles,
    users,
)
from app.organization.public import get_department, get_faculty

ADMIN_ROLE = "system_administrator"
RuleKind = Literal["not_found", "conflict", "invalid"]


class AdminRuleError(Exception):
    def __init__(self, kind: RuleKind, code: str, message: str) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class AdminUser:
    id: UUID
    email: str
    display_name: str
    status: str
    password_change_required: bool
    roles: list[RoleAssignment]
    # RM-094: "password", or "email_code" for accounts created by university-email sign-in.
    sign_in_method: str
    locked_until: datetime | None


def _audit(
    connection: Connection,
    actor: Principal,
    *,
    action: str,
    resource_type: str,
    resource_id: UUID,
    now: datetime,
    details: dict[str, Any] | None = None,
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        actor_user_id=actor.user_id,
        actor_role=None if actor.active_role is None else actor.active_role.role_code,
        occurred_at=now,
        details=details,
    )


def _require_user(connection: Connection, user_id: UUID) -> Any:
    row = (
        connection.execute(select(users).where(users.c.id == user_id).with_for_update())
        .mappings()
        .first()
    )
    if row is None:
        raise AdminRuleError("not_found", "not_found", "Resource not found.")
    return row


def _require_valid_password(password: str) -> None:
    problems = password_problems(password)
    if problems:
        raise AdminRuleError(
            "invalid", "password_policy_failed", "Temporary password " + "; ".join(problems) + "."
        )


def _active_admin_count(connection: Connection, *, now: datetime) -> int:
    return connection.execute(
        select(func.count(func.distinct(user_roles.c.user_id)))
        .select_from(user_roles.join(roles, roles.c.id == user_roles.c.role_id))
        .join(users, users.c.id == user_roles.c.user_id)
        .where(
            roles.c.code == ADMIN_ROLE,
            users.c.status == "active",
            user_roles.c.revoked_at.is_(None),
            user_roles.c.starts_at <= now,
            (user_roles.c.ends_at.is_(None)) | (user_roles.c.ends_at > now),
        )
    ).scalar_one()


def _is_active_admin(connection: Connection, user_id: UUID, *, now: datetime) -> bool:
    return any(
        assignment.role_code == ADMIN_ROLE
        for assignment in valid_assignments(connection, user_id, now=now)
    )


def _admin_user(connection: Connection, row: Any, *, now: datetime) -> AdminUser:
    code_lock = connection.execute(
        select(email_sign_in_codes.c.locked_until).where(
            email_sign_in_codes.c.email == row["email"]
        )
    ).scalar_one_or_none()
    locks = [
        moment for moment in (row["locked_until"], code_lock) if moment is not None and moment > now
    ]
    return AdminUser(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        status=row["status"],
        password_change_required=row["password_change_required"],
        roles=valid_assignments(connection, row["id"], now=now),
        sign_in_method="password" if row["password_hash"] is not None else "email_code",
        locked_until=max(locks) if locks else None,
    )


def list_users(
    connection: Connection, *, offset: int, limit: int, now: datetime
) -> tuple[list[AdminUser], int]:
    rows = connection.execute(
        select(users).order_by(users.c.email).offset(offset).limit(limit)
    ).mappings()
    total = connection.execute(select(func.count()).select_from(users)).scalar_one()
    return [_admin_user(connection, row, now=now) for row in rows], total


def get_user(connection: Connection, user_id: UUID, *, now: datetime) -> AdminUser:
    row = connection.execute(select(users).where(users.c.id == user_id)).mappings().first()
    if row is None:
        raise AdminRuleError("not_found", "not_found", "Resource not found.")
    return _admin_user(connection, row, now=now)


def create_user(
    connection: Connection,
    actor: Principal,
    *,
    email: str,
    display_name: str,
    temporary_password: str,
    now: datetime,
) -> UUID:
    _require_valid_password(temporary_password)
    user_id = uuid4()
    normalized = normalize_email(email)
    try:
        with connection.begin_nested():
            connection.execute(
                users.insert().values(
                    id=user_id,
                    email=normalized,
                    display_name=display_name.strip(),
                    status="active",
                    password_hash=hash_password(temporary_password),
                    password_change_required=True,
                    failed_sign_in_count=0,
                    created_at=now,
                    updated_at=now,
                )
            )
    except IntegrityError as error:
        raise AdminRuleError(
            "conflict", "email_in_use", "A user with this email already exists."
        ) from error
    _audit(
        connection,
        actor,
        action="identity.user_created",
        resource_type="user",
        resource_id=user_id,
        now=now,
        details={"email": normalized, "display_name": display_name.strip()},
    )
    return user_id


def update_user(
    connection: Connection,
    actor: Principal,
    user_id: UUID,
    *,
    display_name: str | None,
    status: str | None,
    now: datetime,
) -> None:
    current = _require_user(connection, user_id)
    changes: dict[str, Any] = {}
    if display_name is not None and display_name.strip() != current["display_name"]:
        changes["display_name"] = display_name.strip()
    if status is not None and status != current["status"]:
        if status == "inactive":
            if user_id == actor.user_id:
                raise AdminRuleError(
                    "conflict", "cannot_deactivate_self", "You cannot deactivate your own account."
                )
            if (
                _is_active_admin(connection, user_id, now=now)
                and _active_admin_count(connection, now=now) <= 1
            ):
                raise AdminRuleError(
                    "conflict",
                    "last_administrator",
                    "At least one active system administrator must remain.",
                )
        changes["status"] = status
    if not changes:
        return
    connection.execute(update(users).where(users.c.id == user_id).values(**changes, updated_at=now))
    if changes.get("status") == "inactive":
        revoke_user_sessions(connection, user_id, now=now)
        # Decision D8 (RM-098): a deactivated account's agents stop at once.
        revoke_user_agent_connections(
            connection, user_id, reason="account_deactivated", actor=actor, now=now
        )
    _audit(
        connection,
        actor,
        action="identity.user_updated",
        resource_type="user",
        resource_id=user_id,
        now=now,
        details={
            "before": {key: current[key] for key in changes},
            "after": changes,
        },
    )


def reset_password(
    connection: Connection,
    actor: Principal,
    user_id: UUID,
    *,
    temporary_password: str,
    now: datetime,
) -> None:
    _require_valid_password(temporary_password)
    current = _require_user(connection, user_id)
    if current["password_hash"] is None:
        # One sign-in method per account (RM-094 D2): the person asks for a new code.
        raise AdminRuleError(
            "conflict",
            "email_code_account",
            "This account signs in with a university email code, not a password.",
        )
    connection.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(
            password_hash=hash_password(temporary_password),
            password_change_required=True,
            failed_sign_in_count=0,
            locked_until=None,
            updated_at=now,
        )
    )
    revoke_user_sessions(connection, user_id, now=now)
    # Decision D8 (RM-098): a reset suggests the account may be compromised.
    revoke_user_agent_connections(
        connection, user_id, reason="password_reset", actor=actor, now=now
    )
    _audit(
        connection,
        actor,
        action="identity.password_reset",
        resource_type="user",
        resource_id=user_id,
        now=now,
    )


def unlock_user(connection: Connection, actor: Principal, user_id: UUID, *, now: datetime) -> None:
    """End a sign-in lockout early, for passwords and email codes alike."""
    current = _require_user(connection, user_id)
    connection.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(failed_sign_in_count=0, locked_until=None, updated_at=now)
    )
    connection.execute(
        update(email_sign_in_codes)
        .where(email_sign_in_codes.c.email == current["email"])
        .values(failed_attempts=0, locked_until=None, updated_at=now)
    )
    _audit(
        connection,
        actor,
        action="identity.user_unlocked",
        resource_type="user",
        resource_id=user_id,
        now=now,
    )


def grant_role(
    connection: Connection,
    actor: Principal,
    user_id: UUID,
    *,
    role_code: str,
    faculty_id: UUID | None,
    department_id: UUID | None,
    starts_at: datetime | None,
    ends_at: datetime | None,
    now: datetime,
) -> UUID:
    _require_user(connection, user_id)
    role = ROLE_DEFINITIONS.get(role_code)
    if role is None:
        raise AdminRuleError("invalid", "unknown_role", "The role does not exist.")
    if not scope_matches_role(role, faculty_id=faculty_id, department_id=department_id):
        raise AdminRuleError(
            "invalid",
            "invalid_role_scope",
            f"The {role.name} role requires {role.scope_level.value} scope.",
        )
    if faculty_id is not None:
        faculty = get_faculty(connection, faculty_id)
        if faculty is None or faculty.status != "active":
            raise AdminRuleError("invalid", "invalid_role_scope", "The faculty is not active.")
    if department_id is not None:
        department = get_department(connection, department_id)
        if department is None or department.status != "active":
            raise AdminRuleError("invalid", "invalid_role_scope", "The department is not active.")
    effective_from = starts_at or now
    if ends_at is not None and ends_at <= effective_from:
        raise AdminRuleError(
            "invalid", "invalid_effective_dates", "The role must end after it starts."
        )
    role_id = connection.execute(select(roles.c.id).where(roles.c.code == role_code)).scalar_one()
    assignment_id = uuid4()
    try:
        with connection.begin_nested():
            connection.execute(
                user_roles.insert().values(
                    id=assignment_id,
                    user_id=user_id,
                    role_id=role_id,
                    faculty_id=faculty_id,
                    department_id=department_id,
                    starts_at=effective_from,
                    ends_at=ends_at,
                    granted_by=actor.user_id,
                    created_at=now,
                )
            )
    except IntegrityError as error:
        raise AdminRuleError(
            "conflict", "role_already_assigned", "The user already holds this role and scope."
        ) from error
    _audit(
        connection,
        actor,
        action="identity.role_granted",
        resource_type="user",
        resource_id=user_id,
        now=now,
        details={
            "assignment_id": str(assignment_id),
            "role_code": role_code,
            "faculty_id": None if faculty_id is None else str(faculty_id),
            "department_id": None if department_id is None else str(department_id),
            "starts_at": effective_from.isoformat(),
            "ends_at": None if ends_at is None else ends_at.isoformat(),
        },
    )
    return assignment_id


def revoke_role(
    connection: Connection,
    actor: Principal,
    user_id: UUID,
    assignment_id: UUID,
    *,
    now: datetime,
) -> None:
    _require_user(connection, user_id)
    row = (
        connection.execute(
            select(user_roles.c.id, roles.c.code)
            .join(roles, roles.c.id == user_roles.c.role_id)
            .where(
                user_roles.c.id == assignment_id,
                user_roles.c.user_id == user_id,
                user_roles.c.revoked_at.is_(None),
            )
            .with_for_update(of=user_roles)
        )
        .mappings()
        .first()
    )
    if row is None:
        raise AdminRuleError("not_found", "not_found", "Resource not found.")
    if row["code"] == ADMIN_ROLE and _active_admin_count(connection, now=now) <= 1:
        remaining = [
            item
            for item in valid_assignments(connection, user_id, now=now)
            if item.role_code == ADMIN_ROLE and item.id != assignment_id
        ]
        if not remaining:
            raise AdminRuleError(
                "conflict",
                "last_administrator",
                "At least one active system administrator must remain.",
            )
    connection.execute(
        update(user_roles)
        .where(user_roles.c.id == assignment_id)
        .values(revoked_at=now, revoked_by=actor.user_id)
    )
    connection.execute(
        update(auth_sessions)
        .where(auth_sessions.c.active_role_assignment_id == assignment_id)
        .values(active_role_assignment_id=None)
    )
    _audit(
        connection,
        actor,
        action="identity.role_revoked",
        resource_type="user",
        resource_id=user_id,
        now=now,
        details={"assignment_id": str(assignment_id), "role_code": row["code"]},
    )


def set_researcher_profile(
    connection: Connection,
    actor: Principal,
    user_id: UUID,
    *,
    department_id: UUID,
    researcher_type: str,
    institutional_identifier: str | None,
    orcid: str | None,
    profile_visibility: str,
    now: datetime,
) -> None:
    _require_user(connection, user_id)
    department = get_department(connection, department_id)
    if department is None or department.status != "active":
        raise AdminRuleError("invalid", "invalid_department", "The department is not active.")
    values = {
        "department_id": department_id,
        "researcher_type": researcher_type,
        "institutional_identifier": institutional_identifier,
        "orcid": orcid,
        "profile_visibility": profile_visibility,
        "updated_at": now,
    }
    existing = connection.execute(
        select(researcher_profiles.c.user_id).where(researcher_profiles.c.user_id == user_id)
    ).first()
    try:
        with connection.begin_nested():
            if existing is None:
                connection.execute(
                    researcher_profiles.insert().values(user_id=user_id, created_at=now, **values)
                )
            else:
                connection.execute(
                    update(researcher_profiles)
                    .where(researcher_profiles.c.user_id == user_id)
                    .values(**values)
                )
    except IntegrityError as error:
        raise AdminRuleError(
            "conflict",
            "institutional_identifier_in_use",
            "The institutional identifier is already in use.",
        ) from error
    _audit(
        connection,
        actor,
        action="identity.researcher_profile_set",
        resource_type="user",
        resource_id=user_id,
        now=now,
        details={
            key: str(value) if isinstance(value, UUID) else value
            for key, value in values.items()
            if key != "updated_at"
        },
    )
