"""Public interface of the identity module: request principals and authorization.

Other modules depend on these FastAPI dependencies instead of reading sessions or
roles directly. Every protected route must use one of them; hidden frontend
controls are never a substitute.
"""

from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import Depends, Request
from sqlalchemy import Connection, Engine, Select, or_, select

from app.identity.policy import Capability, ScopeGrant, ScopeLevel
from app.identity.service import Principal, csrf_matches, resolve_principal
from app.identity.tables import roles, user_roles, users
from app.system.problems import ApplicationProblem

SESSION_COOKIE = "researchmap_session"
CSRF_HEADER = "X-CSRF-Token"
_SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})

__all__ = [
    "CSRF_HEADER",
    "SESSION_COOKIE",
    "Capability",
    "Principal",
    "ScopeGrant",
    "ScopeLevel",
    "authenticated_principal",
    "database_engine",
    "display_names",
    "require_any_capability",
    "require_capability",
    "require_principal",
    "role_holders",
    "utc_now",
]


def utc_now() -> datetime:
    return datetime.now(UTC)


def database_engine(request: Request) -> Engine:
    engine: Engine = request.app.state.database_engine
    return engine


def authentication_required() -> ApplicationProblem:
    return ApplicationProblem(401, "authentication_required", "Sign in to continue.")


def authenticated_principal(
    request: Request,
    engine: Annotated[Engine, Depends(database_engine)],
) -> Principal:
    """The signed-in principal, including one who must still change their password."""
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise authentication_required()
    with engine.begin() as connection:
        principal = resolve_principal(connection, token, now=utc_now())
    if principal is None:
        raise authentication_required()
    if request.method not in _SAFE_METHODS and not csrf_matches(
        principal, request.headers.get(CSRF_HEADER)
    ):
        raise ApplicationProblem(403, "csrf_failed", "The request is missing a valid CSRF token.")
    return principal


def require_principal(
    principal: Annotated[Principal, Depends(authenticated_principal)],
) -> Principal:
    """A signed-in principal allowed to use the workspace."""
    if principal.password_change_required:
        raise ApplicationProblem(
            403,
            "password_change_required",
            "Change your temporary password before continuing.",
        )
    return principal


def require_capability(capability: Capability) -> Callable[[Principal], Principal]:
    def dependency(
        principal: Annotated[Principal, Depends(require_principal)],
    ) -> Principal:
        if not principal.can(capability):
            raise ApplicationProblem(
                403, "forbidden", "Your active role does not allow this action."
            )
        return principal

    return dependency


def require_any_capability(*capabilities: Capability) -> Callable[[Principal], Principal]:
    """Allow an active role holding at least one of the capabilities."""

    def dependency(
        principal: Annotated[Principal, Depends(require_principal)],
    ) -> Principal:
        if not any(principal.can(capability) for capability in capabilities):
            raise ApplicationProblem(
                403, "forbidden", "Your active role does not allow this action."
            )
        return principal

    return dependency


def display_names(connection: Connection, user_ids: Iterable[UUID]) -> dict[UUID, str]:
    """Display names for users the caller is already entitled to show."""
    wanted = set(user_ids)
    if not wanted:
        return {}
    rows = connection.execute(
        select(users.c.id, users.c.display_name).where(users.c.id.in_(wanted))
    ).all()
    return {row.id: row.display_name for row in rows}


def role_holders(role_code: str, *, now: datetime) -> Select[UUID, UUID | None, UUID | None, str]:
    """Active users whose grant of this role is effective now, one row per grant.

    Columns: ``user_id``, ``faculty_id``, ``department_id`` (the grant's scope)
    and ``display_name``.
    A query builder, so callers keep authorization, search and counts in one query.
    """
    return (
        select(
            user_roles.c.user_id,
            user_roles.c.faculty_id,
            user_roles.c.department_id,
            users.c.display_name,
        )
        .join(roles, roles.c.id == user_roles.c.role_id)
        .join(users, users.c.id == user_roles.c.user_id)
        .where(
            roles.c.code == role_code,
            users.c.status == "active",
            user_roles.c.revoked_at.is_(None),
            user_roles.c.starts_at <= now,
            or_(user_roles.c.ends_at.is_(None), user_roles.c.ends_at > now),
        )
    )
