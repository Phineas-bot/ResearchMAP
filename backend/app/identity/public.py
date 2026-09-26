"""Public interface of the identity module: request principals and authorization.

Other modules depend on these FastAPI dependencies instead of reading sessions or
roles directly. Every protected route must use one of them; hidden frontend
controls are never a substitute.
"""

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import Engine

from app.identity.policy import Capability, ScopeGrant, ScopeLevel
from app.identity.service import Principal, csrf_matches, resolve_principal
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
    "require_capability",
    "require_principal",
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
