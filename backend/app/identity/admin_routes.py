from collections.abc import Generator
from contextlib import contextmanager
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import Connection, Engine

from app.identity import admin
from app.identity.public import Capability, database_engine, require_capability, utc_now
from app.identity.schemas import (
    AdminUserPage,
    AdminUserResponse,
    CreateUserRequest,
    GrantRoleRequest,
    ResearcherProfileRequest,
    ResetPasswordRequest,
    UpdateUserRequest,
)
from app.identity.service import Principal, load_profile
from app.identity.views import assignment_view, researcher_profile_view
from app.system.problems import ApplicationProblem

router = APIRouter(prefix="/admin")

EngineDependency = Annotated[Engine, Depends(database_engine)]
Administrator = Annotated[
    Principal, Depends(require_capability(Capability.IDENTITY_ADMINISTRATION))
]
_RULE_STATUS = {"not_found": 404, "conflict": 409, "invalid": 422}


@contextmanager
def _admin_transaction(engine: Engine) -> Generator[Connection]:
    try:
        with engine.begin() as connection:
            yield connection
    except admin.AdminRuleError as error:
        raise ApplicationProblem(_RULE_STATUS[error.kind], error.code, error.message) from error


def _user_view(connection: Connection, user: admin.AdminUser) -> AdminUserResponse:
    profile = load_profile(connection, user.id)
    return AdminUserResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        status="active" if user.status == "active" else "inactive",
        password_change_required=user.password_change_required,
        roles=[assignment_view(connection, assignment) for assignment in user.roles],
        researcher_profile=None
        if profile is None
        else researcher_profile_view(connection, profile.researcher_profile),
        sign_in_method="password" if user.sign_in_method == "password" else "email_code",
        locked_until=user.locked_until,
    )


@router.get("/users", response_model=AdminUserPage)
def list_users(
    _actor: Administrator,
    engine: EngineDependency,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 20,
) -> AdminUserPage:
    with engine.connect() as connection:
        found, total = admin.list_users(
            connection, offset=(page - 1) * page_size, limit=page_size, now=utc_now()
        )
        return AdminUserPage(
            items=[_user_view(connection, user) for user in found],
            page=page,
            page_size=page_size,
            total=total,
        )


@router.post("/users", response_model=AdminUserResponse, status_code=status.HTTP_201_CREATED)
def create_user(
    body: CreateUserRequest, actor: Administrator, engine: EngineDependency
) -> AdminUserResponse:
    now = utc_now()
    with _admin_transaction(engine) as connection:
        user_id = admin.create_user(
            connection,
            actor,
            email=body.email,
            display_name=body.display_name,
            temporary_password=body.temporary_password,
            now=now,
        )
        return _user_view(connection, admin.get_user(connection, user_id, now=now))


@router.patch("/users/{user_id}", response_model=AdminUserResponse)
def update_user(
    user_id: UUID, body: UpdateUserRequest, actor: Administrator, engine: EngineDependency
) -> AdminUserResponse:
    now = utc_now()
    with _admin_transaction(engine) as connection:
        admin.update_user(
            connection,
            actor,
            user_id,
            display_name=body.display_name,
            status=body.status,
            now=now,
        )
        return _user_view(connection, admin.get_user(connection, user_id, now=now))


@router.post("/users/{user_id}/password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    user_id: UUID, body: ResetPasswordRequest, actor: Administrator, engine: EngineDependency
) -> None:
    with _admin_transaction(engine) as connection:
        admin.reset_password(
            connection,
            actor,
            user_id,
            temporary_password=body.temporary_password,
            now=utc_now(),
        )


@router.post("/users/{user_id}/unlock", response_model=AdminUserResponse)
def unlock_user(user_id: UUID, actor: Administrator, engine: EngineDependency) -> AdminUserResponse:
    """RM-094: end a password or email-code lockout before it expires."""
    now = utc_now()
    with _admin_transaction(engine) as connection:
        admin.unlock_user(connection, actor, user_id, now=now)
        return _user_view(connection, admin.get_user(connection, user_id, now=now))


@router.post(
    "/users/{user_id}/role-assignments",
    response_model=AdminUserResponse,
    status_code=status.HTTP_201_CREATED,
)
def grant_role(
    user_id: UUID, body: GrantRoleRequest, actor: Administrator, engine: EngineDependency
) -> AdminUserResponse:
    now = utc_now()
    with _admin_transaction(engine) as connection:
        admin.grant_role(
            connection,
            actor,
            user_id,
            role_code=body.role_code,
            faculty_id=body.faculty_id,
            department_id=body.department_id,
            starts_at=body.starts_at,
            ends_at=body.ends_at,
            now=now,
        )
        return _user_view(connection, admin.get_user(connection, user_id, now=now))


@router.delete(
    "/users/{user_id}/role-assignments/{assignment_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def revoke_role(
    user_id: UUID, assignment_id: UUID, actor: Administrator, engine: EngineDependency
) -> None:
    with _admin_transaction(engine) as connection:
        admin.revoke_role(connection, actor, user_id, assignment_id, now=utc_now())


@router.put("/users/{user_id}/researcher-profile", response_model=AdminUserResponse)
def set_researcher_profile(
    user_id: UUID,
    body: ResearcherProfileRequest,
    actor: Administrator,
    engine: EngineDependency,
) -> AdminUserResponse:
    now = utc_now()
    with _admin_transaction(engine) as connection:
        admin.set_researcher_profile(
            connection,
            actor,
            user_id,
            department_id=body.department_id,
            researcher_type=body.researcher_type,
            institutional_identifier=body.institutional_identifier,
            orcid=body.orcid,
            profile_visibility=body.profile_visibility,
            now=now,
        )
        return _user_view(connection, admin.get_user(connection, user_id, now=now))
