import logging
from dataclasses import replace
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import Engine

from app.governance_audit.public import record_audit
from app.identity.email_sign_in import (
    EmailSignInSettings,
    EnrollmentRequired,
    allowed_address,
    request_code,
    sign_in_with_code,
)
from app.identity.password_reset import (
    PasswordResetError,
    PasswordResetSettings,
    complete_reset,
    request_reset,
)
from app.identity.passwords import password_problems
from app.identity.public import (
    SESSION_COOKIE,
    authenticated_principal,
    browser_principal,
    database_engine,
    require_principal,
    require_session_principal,
    utc_now,
)
from app.identity.schemas import (
    ActiveRoleRequest,
    EmailCodeRequest,
    EmailCodeSignInRequest,
    MeResponse,
    PasswordChangeRequest,
    PasswordResetCompletion,
    PasswordResetRequest,
    SignInRequest,
    UserProfileResponse,
)
from app.identity.service import (
    SESSION_ABSOLUTE_TIMEOUT,
    Principal,
    can_view_profile,
    change_password,
    load_profile,
    resolve_principal,
    revoke_session,
    sign_in,
    switch_active_role,
)
from app.identity.views import me_view, researcher_profile_view
from app.integrations.public import MailDeliveryError, MailSender
from app.system.problems import ApplicationProblem

LOGGER = logging.getLogger(__name__)
router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
SessionPrincipal = Annotated[Principal, Depends(authenticated_principal)]
WorkspacePrincipal = Annotated[Principal, Depends(require_principal)]
# RM-098: a connected agent never signs out, changes the password or switches role.
BrowserPrincipal = Annotated[Principal, Depends(browser_principal)]
BrowserWorkspacePrincipal = Annotated[Principal, Depends(require_session_principal)]


def _secure_cookies(request: Request) -> bool:
    return bool(request.app.state.secure_cookies)


def _set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=int(SESSION_ABSOLUTE_TIMEOUT.total_seconds()),
        path="/api",
        secure=_secure_cookies(request),
        httponly=True,
        samesite="lax",
    )


def _clear_session_cookie(request: Request, response: Response) -> None:
    response.delete_cookie(
        SESSION_COOKIE,
        path="/api",
        secure=_secure_cookies(request),
        httponly=True,
        samesite="lax",
    )


@router.post("/auth/sign-in", response_model=MeResponse)
def sign_in_route(
    body: SignInRequest,
    request: Request,
    response: Response,
    engine: EngineDependency,
) -> MeResponse:
    now = utc_now()
    view: MeResponse | None = None
    with engine.begin() as connection:
        issued = sign_in(connection, email=body.email, password=body.password, now=now)
        if issued is not None:
            principal = resolve_principal(connection, issued.token, now=now)
            assert principal is not None
            view = me_view(connection, principal, now=now)
    if issued is None or view is None:
        raise ApplicationProblem(401, "invalid_credentials", "The email or password is incorrect.")
    _set_session_cookie(request, response, issued.token)
    return view


def _email_sign_in(request: Request) -> EmailSignInSettings:
    settings: EmailSignInSettings = request.app.state.email_sign_in
    return settings


def _mail_sender(request: Request) -> MailSender:
    sender: MailSender = request.app.state.mail_sender
    return sender


def _password_reset(request: Request) -> PasswordResetSettings:
    settings: PasswordResetSettings = request.app.state.password_reset
    return settings


EmailSignIn = Annotated[EmailSignInSettings, Depends(_email_sign_in)]
PasswordReset = Annotated[PasswordResetSettings, Depends(_password_reset)]
Mail = Annotated[MailSender, Depends(_mail_sender)]
_NOT_ALLOWED = ApplicationProblem(
    422,
    "email_domain_not_allowed",
    "This address can't use university sign-in. Use your university email, or sign in "
    "with a password.",
)


class SignInOptions(BaseModel):
    email_code_enabled: bool
    email_code_domains: list[str]
    # RM-104: whether "Forgot password?" is offered.
    password_reset_enabled: bool


@router.get("/auth/sign-in-options", response_model=SignInOptions)
def sign_in_options_route(settings: EmailSignIn, reset: PasswordReset) -> SignInOptions:
    """RM-094: whether university-email sign-in is on, and for which domains."""
    return SignInOptions(
        email_code_enabled=settings.enabled,
        email_code_domains=sorted(settings.domains),
        password_reset_enabled=reset.enabled,
    )


_RESET_UNAVAILABLE = ApplicationProblem(
    404,
    "password_reset_unavailable",
    "Password reset isn't available here. Ask your ResearchMAP administrator to reset it.",
)


@router.post("/auth/password-reset-requests", status_code=status.HTTP_202_ACCEPTED)
def request_password_reset_route(
    body: PasswordResetRequest,
    settings: PasswordReset,
    sender: Mail,
    engine: EngineDependency,
) -> dict[str, str]:
    """RM-104: always the same answer, so nothing is revealed about accounts.

    Only eligible accounts are emailed, so a delivery failure is never reported to the
    caller: it would show that the account exists. The transaction rolls back (no link
    exists that nobody received) and the failure is logged for operators.
    """
    if not settings.enabled:
        raise _RESET_UNAVAILABLE
    try:
        with engine.begin() as connection:
            request_reset(connection, sender, settings, email=body.email, now=utc_now())
    except MailDeliveryError:
        LOGGER.warning("password reset email not sent; no link was created")
    return {"status": "accepted"}


@router.post("/auth/password-resets", status_code=status.HTTP_204_NO_CONTENT)
def complete_password_reset_route(
    body: PasswordResetCompletion, settings: PasswordReset, engine: EngineDependency
) -> None:
    """RM-104: set a new password from a reset link. Every session and agent ends."""
    if not settings.enabled:
        raise _RESET_UNAVAILABLE
    try:
        with engine.begin() as connection:
            complete_reset(
                connection, token=body.token, new_password=body.new_password, now=utc_now()
            )
    except PasswordResetError as error:
        if error.problems:
            raise ApplicationProblem(
                422,
                error.code,
                error.message,
                {
                    "field_errors": [
                        {"field": "body.new_password", "message": problem}
                        for problem in error.problems
                    ]
                },
            ) from error
        raise ApplicationProblem(400, error.code, error.message) from error


@router.post("/auth/email-code", status_code=status.HTTP_202_ACCEPTED)
def request_email_code_route(
    body: EmailCodeRequest,
    settings: EmailSignIn,
    sender: Mail,
    engine: EngineDependency,
) -> dict[str, str]:
    """Always the same answer for an allowed address: nothing is revealed about accounts."""
    if not settings.enabled or not allowed_address(settings, body.email):
        raise _NOT_ALLOWED
    try:
        with engine.begin() as connection:
            request_code(connection, sender, settings, email=body.email, now=utc_now())
    except MailDeliveryError as error:
        raise ApplicationProblem(
            503, "email_unavailable", "We couldn't send the email right now. Try again later."
        ) from error
    return {"status": "accepted"}


@router.post("/auth/email-code/sign-in", response_model=MeResponse)
def email_code_sign_in_route(
    body: EmailCodeSignInRequest,
    settings: EmailSignIn,
    request: Request,
    response: Response,
    engine: EngineDependency,
) -> MeResponse:
    if not settings.enabled:
        raise _NOT_ALLOWED
    now = utc_now()
    view: MeResponse | None = None
    with engine.begin() as connection:
        result = sign_in_with_code(
            connection,
            settings,
            email=body.email,
            code=body.code,
            department_id=body.department_id,
            researcher_type=body.researcher_type,
            now=now,
        )
        if result is not None and not isinstance(result, EnrollmentRequired):
            principal = resolve_principal(connection, result.token, now=now)
            assert principal is not None
            view = me_view(connection, principal, now=now)
    if isinstance(result, EnrollmentRequired):
        # The code was correct: the person reads this mailbox, so it is safe to say
        # there is no account yet and ask where they belong.
        raise ApplicationProblem(
            409,
            "enrollment_required",
            "Choose your department to finish creating your account.",
            {
                "departments": [
                    {"id": str(item.id), "name": item.name, "faculty_name": item.faculty_name}
                    for item in result.departments
                ]
            },
        )
    if result is None or view is None:
        raise ApplicationProblem(401, "invalid_credentials", "The email or code is incorrect.")
    _set_session_cookie(request, response, result.token)
    return view


@router.post("/auth/sign-out", status_code=status.HTTP_204_NO_CONTENT)
def sign_out_route(
    principal: BrowserPrincipal,
    request: Request,
    response: Response,
    engine: EngineDependency,
) -> None:
    now = utc_now()
    with engine.begin() as connection:
        revoke_session(connection, principal.session_id, now=now)
        record_audit(
            connection,
            action="identity.signed_out",
            resource_type="user",
            resource_id=principal.user_id,
            actor_user_id=principal.user_id,
            actor_role=None if principal.active_role is None else principal.active_role.role_code,
            occurred_at=now,
            details={"session_id": str(principal.session_id)},
        )
    _clear_session_cookie(request, response)


@router.post("/auth/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password_route(
    body: PasswordChangeRequest,
    principal: BrowserPrincipal,
    engine: EngineDependency,
) -> None:
    problems = password_problems(body.new_password)
    if problems:
        raise ApplicationProblem(
            422,
            "validation_failed",
            "The new password does not meet the password policy.",
            {"field_errors": [{"field": "body.new_password", "message": p} for p in problems]},
        )
    with engine.begin() as connection:
        changed = change_password(
            connection,
            principal,
            current_password=body.current_password,
            new_password=body.new_password,
            now=utc_now(),
        )
    if not changed:
        raise ApplicationProblem(403, "invalid_credentials", "The current password is incorrect.")


@router.get("/me", response_model=MeResponse)
def me_route(principal: SessionPrincipal, engine: EngineDependency) -> MeResponse:
    with engine.connect() as connection:
        return me_view(connection, principal, now=utc_now())


@router.put("/me/active-role", response_model=MeResponse)
def switch_role_route(
    body: ActiveRoleRequest,
    principal: BrowserWorkspacePrincipal,
    engine: EngineDependency,
) -> MeResponse:
    now = utc_now()
    view: MeResponse | None = None
    with engine.begin() as connection:
        assignment = switch_active_role(connection, principal, body.assignment_id, now=now)
        if assignment is not None:
            view = me_view(connection, replace(principal, active_role=assignment), now=now)
    if view is None:
        raise ApplicationProblem(
            403,
            "role_assignment_unavailable",
            "That role is not available to you.",
        )
    return view


@router.get("/users/{user_id}", response_model=UserProfileResponse)
def user_profile_route(
    user_id: UUID,
    principal: WorkspacePrincipal,
    engine: EngineDependency,
) -> UserProfileResponse:
    with engine.connect() as connection:
        profile = load_profile(connection, user_id)
        # Out-of-scope and missing users are indistinguishable to the caller.
        if profile is None or not can_view_profile(principal, profile):
            raise ApplicationProblem(404, "not_found", "Resource not found.")
        return UserProfileResponse(
            id=profile.id,
            display_name=profile.display_name,
            email=profile.email,
            status="active" if profile.status == "active" else "inactive",
            researcher_profile=researcher_profile_view(connection, profile.researcher_profile),
        )
