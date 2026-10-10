"""HTTP contracts for faculty standards and exact-version compliance evidence."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.quality_integrity.compliance_routes import router as compliance_router
from app.quality_integrity.standards import (
    StandardRuleError,
    StandardVersion,
    activate_version,
    create_next_version,
    create_profile,
    list_versions,
    revise_draft,
    validate_version,
)
from app.system.problems import ApplicationProblem

router = APIRouter()
router.include_router(compliance_router)
EngineDependency = Annotated[Engine, Depends(database_engine)]
Viewer = Annotated[Principal, Depends(require_principal)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except StandardRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message) from error


class _Rule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=100)
    severity: Literal["INFO", "WARNING", "ERROR"]
    title: str = Field(min_length=1, max_length=200)


class RequiredSectionRule(_Rule):
    type: Literal["REQUIRED_SECTION"]
    section_title: str = Field(min_length=1, max_length=200)
    # Other titles the section may have, such as "Related Work" (RM-107).
    alternatives: list[str] | None = Field(default=None, max_length=10)


class MinimumReferenceRule(_Rule):
    type: Literal["MIN_REFERENCE_COUNT"]
    minimum: int = Field(ge=0, le=10_000)


class MaximumPdfPagesRule(_Rule):
    type: Literal["MAX_PDF_PAGE_COUNT"]
    maximum: int = Field(ge=1, le=10_000)


class RangeRule(BaseModel):
    """A count with an optional minimum and maximum (RM-107). Its severity follows from the
    limit crossed: below the minimum is an error, above the maximum a warning."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=100)
    type: Literal["PDF_PAGE_COUNT", "ABSTRACT_WORD_COUNT", "KEYWORD_COUNT", "MAIN_TEXT_WORD_COUNT"]
    title: str = Field(min_length=1, max_length=200)
    minimum: int | None = Field(default=None, ge=0, le=1_000_000)
    maximum: int | None = Field(default=None, ge=0, le=1_000_000)


RuleDefinition = Annotated[
    RequiredSectionRule | MinimumReferenceRule | MaximumPdfPagesRule | RangeRule,
    Field(discriminator="type"),
]


class CreateStandardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    faculty_id: UUID
    research_type: Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]
    submission_requirement_code: str = Field(min_length=1, max_length=40, pattern=r"^[A-Z0-9_]+$")
    rules_schema_version: Literal[1]
    rules: list[RuleDefinition] = Field(min_length=1, max_length=100)


class UpdateStandardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rules_schema_version: Literal[1]
    rules: list[RuleDefinition] = Field(min_length=1, max_length=100)


class ActivateStandardRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    effective_at: datetime
    rationale: str = Field(min_length=10, max_length=2000)


class ScopeView(BaseModel):
    faculty_id: UUID
    research_type: str
    submission_requirement_code: str


class VersionActivationView(BaseModel):
    id: UUID
    effective_at: datetime
    rationale: str
    activated_at: datetime


class StandardVersionView(BaseModel):
    id: UUID
    profile_id: UUID
    scope: ScopeView
    version: int
    status: Literal["DRAFT", "VALIDATED"]
    rules_schema_version: int
    rules: list[dict[str, object]]
    created_at: datetime
    updated_at: datetime
    validated_at: datetime | None
    activation: VersionActivationView | None = None


class StandardListView(BaseModel):
    items: list[StandardVersionView]


class ActivationView(BaseModel):
    id: UUID
    standard_version_id: UUID
    effective_at: datetime
    rationale: str


def _view(item: StandardVersion) -> StandardVersionView:
    return StandardVersionView(
        id=item.id,
        profile_id=item.profile_id,
        scope=ScopeView(
            faculty_id=item.faculty_id,
            research_type=item.research_type,
            submission_requirement_code=item.submission_requirement_code,
        ),
        version=item.version_number,
        status=cast(Literal["DRAFT", "VALIDATED"], item.status),
        rules_schema_version=item.rules_schema_version,
        rules=list(item.rules),
        created_at=item.created_at,
        updated_at=item.updated_at,
        validated_at=item.validated_at,
        activation=(
            None
            if item.activation is None
            else VersionActivationView(
                id=item.activation.id,
                effective_at=item.activation.effective_at,
                rationale=item.activation.rationale,
                activated_at=item.activation.activated_at,
            )
        ),
    )


def _rules(items: list[RuleDefinition]) -> list[dict[str, object]]:
    # Unset optional fields are left out, so a stored rule says only what was set.
    return [item.model_dump(mode="json", exclude_none=True) for item in items]


@router.post(
    "/standard-profiles",
    response_model=StandardVersionView,
    status_code=status.HTTP_201_CREATED,
)
def create_standard_route(
    command: CreateStandardRequest,
    principal: Viewer,
    engine: EngineDependency,
) -> StandardVersionView:
    with _transaction(engine, write=True) as connection:
        created = create_profile(
            connection,
            principal,
            faculty_id=command.faculty_id,
            research_type=command.research_type,
            requirement_code=command.submission_requirement_code,
            rules_schema_version=command.rules_schema_version,
            rules=_rules(command.rules),
            now=utc_now(),
        )
    return _view(created)


@router.get("/standard-profiles", response_model=StandardListView)
def list_standards_route(
    faculty_id: UUID, principal: Viewer, engine: EngineDependency
) -> StandardListView:
    with _transaction(engine, write=False) as connection:
        items = list_versions(connection, principal, faculty_id)
    return StandardListView(items=[_view(item) for item in items])


@router.patch("/standard-versions/{version_id}", response_model=StandardVersionView)
def update_standard_route(
    version_id: UUID,
    command: UpdateStandardRequest,
    principal: Viewer,
    engine: EngineDependency,
) -> StandardVersionView:
    with _transaction(engine, write=True) as connection:
        updated = revise_draft(
            connection,
            principal,
            version_id,
            rules_schema_version=command.rules_schema_version,
            rules=_rules(command.rules),
            now=utc_now(),
        )
    return _view(updated)


@router.post("/standard-versions/{version_id}/validate", response_model=StandardVersionView)
def validate_standard_route(
    version_id: UUID, principal: Viewer, engine: EngineDependency
) -> StandardVersionView:
    with _transaction(engine, write=True) as connection:
        validated = validate_version(connection, principal, version_id, now=utc_now())
    return _view(validated)


@router.post(
    "/standard-versions/{version_id}/activations",
    response_model=ActivationView,
    status_code=status.HTTP_201_CREATED,
)
def activate_standard_route(
    version_id: UUID,
    command: ActivateStandardRequest,
    principal: Viewer,
    engine: EngineDependency,
    response: Response,
) -> ActivationView:
    now = utc_now()
    offset = command.effective_at.utcoffset()
    if offset is None or offset.total_seconds() != 0:
        raise ApplicationProblem(
            422, "effective_time_must_be_utc", "The effective time must include the UTC offset."
        )
    with _transaction(engine, write=True) as connection:
        activation_id = activate_version(
            connection,
            principal,
            version_id,
            effective_at=command.effective_at,
            rationale=command.rationale,
            now=now,
        )
    response.headers["Location"] = f"/api/v1/standard-activations/{activation_id}"
    return ActivationView(
        id=activation_id,
        standard_version_id=version_id,
        effective_at=command.effective_at,
        rationale=command.rationale,
    )


@router.post(
    "/standard-profiles/{profile_id}/versions",
    response_model=StandardVersionView,
    status_code=status.HTTP_201_CREATED,
)
def create_standard_version_route(
    profile_id: UUID, principal: Viewer, engine: EngineDependency
) -> StandardVersionView:
    with _transaction(engine, write=True) as connection:
        created = create_next_version(connection, principal, profile_id, now=utc_now())
    return _view(created)
