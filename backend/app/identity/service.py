"""Identity use cases: sign-in, sessions, active roles, and scoped profile reads."""

import hashlib
import hmac
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID, uuid4

from sqlalchemy import Connection, and_, or_, select, update

from app.governance_audit.public import record_audit
from app.identity.passwords import hash_password, needs_rehash, verify_password
from app.identity.policy import (
    ROLE_DEFINITIONS,
    ROLE_ORDER,
    Capability,
    ScopeGrant,
    ScopeLevel,
)
from app.identity.tables import auth_sessions, researcher_profiles, roles, user_roles, users
from app.organization.public import get_department

SESSION_IDLE_TIMEOUT = timedelta(minutes=30)
SESSION_ABSOLUTE_TIMEOUT = timedelta(hours=12)
SESSION_TOUCH_INTERVAL = timedelta(minutes=1)
MAX_FAILED_SIGN_INS = 5
LOCKOUT_DURATION = timedelta(minutes=15)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True, slots=True)
class RoleAssignment:
    id: UUID
    role_code: str
    role_name: str
    scope: ScopeGrant
    starts_at: datetime
    ends_at: datetime | None

    @property
    def capabilities(self) -> frozenset[Capability]:
        return ROLE_DEFINITIONS[self.role_code].capabilities


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: UUID
    email: str
    display_name: str
    session_id: UUID
    csrf_token: str
    password_change_required: bool
    active_role: RoleAssignment | None
    # RM-098: set when a connected agent acts for the user (ADR-016); None for sessions.
    agent_connection_id: UUID | None = None

    @property
    def capabilities(self) -> frozenset[Capability]:
        return frozenset() if self.active_role is None else self.active_role.capabilities

    def can(self, capability: Capability) -> bool:
        return capability in self.capabilities


@dataclass(frozen=True, slots=True)
class IssuedSession:
    token: str
    session_id: UUID
    user_id: UUID


def valid_assignments(
    connection: Connection, user_id: UUID, *, now: datetime
) -> list[RoleAssignment]:
    """Unrevoked, currently effective role assignments in stable role order."""
    rows = connection.execute(
        select(
            user_roles.c.id,
            user_roles.c.faculty_id,
            user_roles.c.department_id,
            user_roles.c.starts_at,
            user_roles.c.ends_at,
            roles.c.code,
            roles.c.name,
            roles.c.scope_level,
        )
        .join(roles, roles.c.id == user_roles.c.role_id)
        .where(
            user_roles.c.user_id == user_id,
            user_roles.c.revoked_at.is_(None),
            user_roles.c.starts_at <= now,
            or_(user_roles.c.ends_at.is_(None), user_roles.c.ends_at > now),
        )
    ).mappings()
    assignments = [
        RoleAssignment(
            id=row["id"],
            role_code=row["code"],
            role_name=row["name"],
            scope=ScopeGrant(
                level=ScopeLevel(row["scope_level"]),
                faculty_id=row["faculty_id"],
                department_id=row["department_id"],
            ),
            starts_at=row["starts_at"],
            ends_at=row["ends_at"],
        )
        for row in rows
        if row["code"] in ROLE_DEFINITIONS
    ]
    return sorted(assignments, key=lambda item: (ROLE_ORDER.index(item.role_code), str(item.id)))


def sign_in(
    connection: Connection, *, email: str, password: str, now: datetime
) -> IssuedSession | None:
    """Return a new session, or None for any failure without revealing which one."""
    user = (
        connection.execute(
            select(users).where(users.c.email == normalize_email(email)).with_for_update()
        )
        .mappings()
        .first()
    )
    if user is None:
        verify_password(None, password)
        return None
    if user["locked_until"] is not None and user["locked_until"] > now:
        verify_password(None, password)
        return None
    if not verify_password(user["password_hash"], password):
        failures = user["failed_sign_in_count"] + 1
        locked = failures >= MAX_FAILED_SIGN_INS
        connection.execute(
            update(users)
            .where(users.c.id == user["id"])
            .values(
                failed_sign_in_count=0 if locked else failures,
                locked_until=now + LOCKOUT_DURATION if locked else user["locked_until"],
            )
        )
        if locked:
            record_audit(
                connection,
                action="identity.sign_in_locked",
                resource_type="user",
                resource_id=user["id"],
                actor_user_id=None,
                actor_role=None,
                occurred_at=now,
                details={"lockout_minutes": int(LOCKOUT_DURATION.total_seconds() // 60)},
            )
        return None
    if user["status"] != "active":
        return None

    values: dict[str, object] = {
        "failed_sign_in_count": 0,
        "locked_until": None,
        "last_sign_in_at": now,
    }
    if needs_rehash(user["password_hash"]):
        values["password_hash"] = hash_password(password)
    connection.execute(update(users).where(users.c.id == user["id"]).values(**values))

    return start_session(connection, user["id"], now=now, method="password")


def starting_role(connection: Connection, user_id: UUID, *, now: datetime) -> RoleAssignment | None:
    """The role used last, while it is still valid; otherwise the first in role order."""
    assignments = valid_assignments(connection, user_id, now=now)
    remembered = connection.execute(
        select(users.c.last_active_role_assignment_id).where(users.c.id == user_id)
    ).scalar_one_or_none()
    return next(
        (item for item in assignments if item.id == remembered),
        assignments[0] if assignments else None,
    )


def start_session(
    connection: Connection, user_id: UUID, *, now: datetime, method: str
) -> IssuedSession:
    """Open a session for an authenticated, active user and audit the sign-in."""
    role = starting_role(connection, user_id, now=now)
    issued = create_session(
        connection,
        user_id=user_id,
        active_role_assignment_id=None if role is None else role.id,
        now=now,
    )
    record_audit(
        connection,
        action="identity.signed_in",
        resource_type="user",
        resource_id=user_id,
        actor_user_id=user_id,
        actor_role=None if role is None else role.role_code,
        occurred_at=now,
        details={"session_id": str(issued.session_id), "method": method},
    )
    return issued


def create_session(
    connection: Connection,
    *,
    user_id: UUID,
    active_role_assignment_id: UUID | None,
    now: datetime,
) -> IssuedSession:
    token = secrets.token_urlsafe(32)
    session_id = uuid4()
    connection.execute(
        auth_sessions.insert().values(
            id=session_id,
            user_id=user_id,
            token_hash=_token_hash(token),
            csrf_token=secrets.token_urlsafe(32),
            active_role_assignment_id=active_role_assignment_id,
            created_at=now,
            last_seen_at=now,
            idle_expires_at=now + SESSION_IDLE_TIMEOUT,
            absolute_expires_at=now + SESSION_ABSOLUTE_TIMEOUT,
        )
    )
    return IssuedSession(token=token, session_id=session_id, user_id=user_id)


def resolve_principal(connection: Connection, token: str, *, now: datetime) -> Principal | None:
    """Resolve a live session for an active user; expired or revoked sessions are None."""
    row = (
        connection.execute(
            select(
                auth_sessions.c.id,
                auth_sessions.c.csrf_token,
                auth_sessions.c.active_role_assignment_id,
                auth_sessions.c.last_seen_at,
                auth_sessions.c.absolute_expires_at,
                users.c.id.label("user_id"),
                users.c.email,
                users.c.display_name,
                users.c.password_change_required,
            )
            .join(users, users.c.id == auth_sessions.c.user_id)
            .where(
                auth_sessions.c.token_hash == _token_hash(token),
                auth_sessions.c.revoked_at.is_(None),
                auth_sessions.c.idle_expires_at > now,
                auth_sessions.c.absolute_expires_at > now,
                users.c.status == "active",
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    if now - row["last_seen_at"] >= SESSION_TOUCH_INTERVAL:
        connection.execute(
            update(auth_sessions)
            .where(auth_sessions.c.id == row["id"])
            .values(
                last_seen_at=now,
                idle_expires_at=min(now + SESSION_IDLE_TIMEOUT, row["absolute_expires_at"]),
            )
        )
    active_role = None
    if row["active_role_assignment_id"] is not None:
        active_role = next(
            (
                assignment
                for assignment in valid_assignments(connection, row["user_id"], now=now)
                if assignment.id == row["active_role_assignment_id"]
            ),
            None,
        )
    return Principal(
        user_id=row["user_id"],
        email=row["email"],
        display_name=row["display_name"],
        session_id=row["id"],
        csrf_token=row["csrf_token"],
        password_change_required=row["password_change_required"],
        active_role=active_role,
    )


def csrf_matches(principal: Principal, supplied: str | None) -> bool:
    return supplied is not None and hmac.compare_digest(principal.csrf_token, supplied)


def revoke_session(connection: Connection, session_id: UUID, *, now: datetime) -> None:
    connection.execute(
        update(auth_sessions)
        .where(auth_sessions.c.id == session_id, auth_sessions.c.revoked_at.is_(None))
        .values(revoked_at=now)
    )


def revoke_user_sessions(
    connection: Connection, user_id: UUID, *, now: datetime, keep: UUID | None = None
) -> None:
    conditions = [auth_sessions.c.user_id == user_id, auth_sessions.c.revoked_at.is_(None)]
    if keep is not None:
        conditions.append(auth_sessions.c.id != keep)
    connection.execute(update(auth_sessions).where(and_(*conditions)).values(revoked_at=now))


def switch_active_role(
    connection: Connection, principal: Principal, assignment_id: UUID, *, now: datetime
) -> RoleAssignment | None:
    """Activate one of the principal's own valid assignments; None if not available."""
    assignment = next(
        (
            item
            for item in valid_assignments(connection, principal.user_id, now=now)
            if item.id == assignment_id
        ),
        None,
    )
    if assignment is None:
        return None
    connection.execute(
        update(auth_sessions)
        .where(auth_sessions.c.id == principal.session_id)
        .values(active_role_assignment_id=assignment.id)
    )
    connection.execute(
        update(users)
        .where(users.c.id == principal.user_id)
        .values(last_active_role_assignment_id=assignment.id)
    )
    record_audit(
        connection,
        action="identity.active_role_switched",
        resource_type="user",
        resource_id=principal.user_id,
        actor_user_id=principal.user_id,
        actor_role=assignment.role_code,
        occurred_at=now,
        details={
            "from_assignment_id": None
            if principal.active_role is None
            else str(principal.active_role.id),
            "to_assignment_id": str(assignment.id),
        },
    )
    return assignment


def change_password(
    connection: Connection,
    principal: Principal,
    *,
    current_password: str,
    new_password: str,
    now: datetime,
) -> bool:
    current_hash = connection.execute(
        select(users.c.password_hash).where(users.c.id == principal.user_id).with_for_update()
    ).scalar_one()
    if not verify_password(current_hash, current_password):
        return False
    connection.execute(
        update(users)
        .where(users.c.id == principal.user_id)
        .values(
            password_hash=hash_password(new_password),
            password_change_required=False,
            updated_at=now,
        )
    )
    revoke_user_sessions(connection, principal.user_id, now=now, keep=principal.session_id)
    record_audit(
        connection,
        action="identity.password_changed",
        resource_type="user",
        resource_id=principal.user_id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
    )
    return True


@dataclass(frozen=True, slots=True)
class ResearcherProfile:
    department_id: UUID
    faculty_id: UUID
    researcher_type: str
    institutional_identifier: str | None
    orcid: str | None
    profile_visibility: str


@dataclass(frozen=True, slots=True)
class UserProfile:
    id: UUID
    email: str
    display_name: str
    status: str
    researcher_profile: ResearcherProfile | None


def load_profile(connection: Connection, user_id: UUID) -> UserProfile | None:
    row = (
        connection.execute(
            select(
                users.c.id,
                users.c.email,
                users.c.display_name,
                users.c.status,
                researcher_profiles.c.department_id,
                researcher_profiles.c.researcher_type,
                researcher_profiles.c.institutional_identifier,
                researcher_profiles.c.orcid,
                researcher_profiles.c.profile_visibility,
            )
            .select_from(
                users.outerjoin(researcher_profiles, researcher_profiles.c.user_id == users.c.id)
            )
            .where(users.c.id == user_id)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    profile = None
    if row["department_id"] is not None:
        department = get_department(connection, row["department_id"])
        assert department is not None
        profile = ResearcherProfile(
            department_id=department.id,
            faculty_id=department.faculty_id,
            researcher_type=row["researcher_type"],
            institutional_identifier=row["institutional_identifier"],
            orcid=row["orcid"],
            profile_visibility=row["profile_visibility"],
        )
    return UserProfile(
        id=row["id"],
        email=row["email"],
        display_name=row["display_name"],
        status=row["status"],
        researcher_profile=profile,
    )


def can_view_profile(principal: Principal, profile: UserProfile) -> bool:
    """Self, or a scoped directory reader whose active scope covers the user's unit."""
    if principal.user_id == profile.id:
        return True
    role = principal.active_role
    if role is None or not principal.can(Capability.USERS_READ_SCOPED):
        return False
    if role.scope.level is ScopeLevel.INSTITUTION:
        return True
    unit = profile.researcher_profile
    return unit is not None and role.scope.covers(
        faculty_id=unit.faculty_id, department_id=unit.department_id
    )
