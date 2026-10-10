from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

ResearcherType = Literal["bsc_student", "masters_student", "faculty_researcher"]
ProfileVisibility = Literal["internal", "restricted"]
UserStatus = Literal["active", "inactive"]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class SignInRequest(StrictModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class EmailCodeRequest(StrictModel):
    """RM-094: ask for a personal sign-in code at a university address."""

    email: str = Field(min_length=3, max_length=320)


class EmailCodeSignInRequest(StrictModel):
    """RM-094: sign in with a personal code; the first time also names where you belong."""

    email: str = Field(min_length=3, max_length=320)
    code: str = Field(min_length=1, max_length=64)
    department_id: UUID | None = None
    researcher_type: ResearcherType | None = None


class PasswordResetRequest(StrictModel):
    """RM-104: ask for a password reset link."""

    email: str = Field(min_length=3, max_length=320)


class PasswordResetCompletion(StrictModel):
    """RM-104: choose a new password with the token from a reset link."""

    token: str = Field(min_length=20, max_length=200)
    new_password: str = Field(min_length=1, max_length=1024)


class PasswordChangeRequest(StrictModel):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


class ActiveRoleRequest(StrictModel):
    assignment_id: UUID


class OrganizationUnit(BaseModel):
    id: UUID
    code: str
    name: str


class RoleScope(BaseModel):
    level: Literal["institution", "faculty", "department"]
    faculty: OrganizationUnit | None = None
    department: OrganizationUnit | None = None


class RoleAssignmentView(BaseModel):
    assignment_id: UUID
    role_code: str
    role_name: str
    scope: RoleScope
    starts_at: datetime
    ends_at: datetime | None


class ResearcherProfileView(BaseModel):
    department: OrganizationUnit
    faculty: OrganizationUnit
    researcher_type: ResearcherType
    institutional_identifier: str | None
    orcid: str | None
    profile_visibility: ProfileVisibility


class UserSummary(BaseModel):
    id: UUID
    email: str
    display_name: str


class MeResponse(BaseModel):
    user: UserSummary
    password_change_required: bool
    active_role: RoleAssignmentView | None
    roles: list[RoleAssignmentView]
    capabilities: list[str]
    researcher_profile: ResearcherProfileView | None
    csrf_token: str


class UserProfileResponse(BaseModel):
    id: UUID
    display_name: str
    email: str
    status: UserStatus
    researcher_profile: ResearcherProfileView | None


class AdminUserResponse(BaseModel):
    id: UUID
    email: str
    display_name: str
    status: UserStatus
    password_change_required: bool
    roles: list[RoleAssignmentView]
    researcher_profile: ResearcherProfileView | None
    sign_in_method: Literal["password", "email_code"]
    locked_until: datetime | None


class AdminUserPage(BaseModel):
    items: list[AdminUserResponse]
    page: int
    page_size: int
    total: int


class CreateUserRequest(StrictModel):
    email: str = Field(min_length=3, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=200)
    temporary_password: str = Field(min_length=1, max_length=1024)


class UpdateUserRequest(StrictModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=200)
    status: UserStatus | None = None


class ResetPasswordRequest(StrictModel):
    temporary_password: str = Field(min_length=1, max_length=1024)


class GrantRoleRequest(StrictModel):
    role_code: str = Field(min_length=1, max_length=50)
    faculty_id: UUID | None = None
    department_id: UUID | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None


class ResearcherProfileRequest(StrictModel):
    department_id: UUID
    researcher_type: ResearcherType
    institutional_identifier: str | None = Field(default=None, min_length=1, max_length=100)
    orcid: str | None = Field(default=None, pattern=r"^\d{4}-\d{4}-\d{4}-\d{3}[\dX]$")
    profile_visibility: ProfileVisibility = "internal"
