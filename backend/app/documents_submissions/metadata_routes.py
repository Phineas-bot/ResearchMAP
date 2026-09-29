"""Metadata candidates and validated submission metadata (RM-033), as approved on issue #25.

The registered ResearchWork title and the validated document title are separate fields:
validating a document never renames the work or its proposal.
"""

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Response, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import Connection, Engine

from app.documents_submissions.metadata import (
    Candidate,
    CandidateStatus,
    Decision,
    DecisionKind,
    MetadataField,
    MetadataRuleError,
    SubmissionMetadata,
    ValidatedValue,
    decide,
    normalized_input,
    validation_refusal,
    work_metadata,
)
from app.documents_submissions.requirements import deliverables
from app.documents_submissions.routes import EngineDependency, IdempotencyKey, PersonView, Viewer
from app.identity.public import display_names, utc_now
from app.research_lifecycle.public import work_access
from app.system.problems import ApplicationProblem

router = APIRouter()


class SourceView(BaseModel):
    submission_version_id: UUID
    version_number: int
    processing_run_id: UUID
    # A PDF page, or null for a DOCX, whose offsets count through the whole document.
    page_number: int | None
    start_offset: int | None
    end_offset: int | None


class ExtractorView(BaseModel):
    name: str
    version: str


class DecisionView(BaseModel):
    id: UUID
    decision: DecisionKind
    corrected_value: str | None
    corrected_keywords: list[str] | None
    rationale: str | None
    decided_by: PersonView
    # The role the person was acting in.
    decided_as: str | None
    decided_at: datetime


class CandidateView(BaseModel):
    id: UUID
    field: MetadataField
    outcome: Literal["FOUND", "NOT_FOUND"]
    confidence: Literal["LABELED", "POSITIONAL", "NOT_APPLICABLE"]
    # The extracted text exactly as found. Plain text: never render it as markup.
    extracted_value: str | None
    # Keywords only: the extracted list, normalized.
    normalized_keywords: list[str] | None
    source: SourceView
    extractor: ExtractorView
    created_at: datetime
    # The source version is submitted, so the candidate can be decided.
    submitted: bool
    status: CandidateStatus
    # The caller may decide it now.
    can_decide: bool
    decision: DecisionView | None
    superseded_by: UUID | None
    superseded_at: datetime | None


class ValidatedView(BaseModel):
    field: MetadataField
    revision: int
    value: str | None
    keywords: list[str] | None
    source_candidate_id: UUID
    decision_id: UUID
    validated_by: PersonView
    validated_at: datetime


class RequirementView(BaseModel):
    code: str
    label: str


class SubmissionMetadataView(BaseModel):
    submission_id: UUID
    requirement: RequirementView
    # The current validated values; null until a candidate is accepted or corrected.
    validated_document_title: ValidatedView | None
    validated_abstract: ValidatedView | None
    validated_keywords: ValidatedView | None
    # Every validated revision, newest first.
    history: list[ValidatedView]
    # The candidates the caller may see: newest version first, then field order.
    candidates: list[CandidateView]


class WorkMetadataView(BaseModel):
    research_work_id: UUID
    # The title the work was registered with. Validated document metadata never changes it.
    registered_title: str
    # The caller may validate this work's metadata.
    can_validate: bool
    submissions: list[SubmissionMetadataView]


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: DecisionKind
    # CORRECT on a title or abstract. Length rules apply after trimming, with field errors.
    corrected_value: str | None = Field(default=None, max_length=20000)
    # CORRECT on keywords.
    corrected_keywords: list[str] | None = Field(default=None, max_length=100)
    rationale: str | None = Field(default=None, max_length=10000)


class DecisionResponse(BaseModel):
    candidate_id: UUID
    decision: DecisionView
    # The validated revision this decision created; null for a rejection.
    validated: ValidatedView | None


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except MetadataRuleError as error:
        raise ApplicationProblem(error.status, error.code, error.message, error.details) from error


def _people(connection: Connection, ids: Iterable[UUID]) -> dict[UUID, PersonView]:
    wanted = set(ids)
    names = display_names(connection, wanted)
    return {user: PersonView(id=user, display_name=names.get(user, "")) for user in wanted}


def _decision_view(decision: Decision, people: dict[UUID, PersonView]) -> DecisionView:
    return DecisionView(
        id=decision.id,
        decision=decision.decision,
        corrected_value=decision.corrected_value,
        corrected_keywords=None
        if decision.corrected_keywords is None
        else list(decision.corrected_keywords),
        rationale=decision.rationale,
        decided_by=people[decision.decided_by],
        decided_as=decision.decided_as,
        decided_at=decision.decided_at,
    )


def _validated_view(value: ValidatedValue, people: dict[UUID, PersonView]) -> ValidatedView:
    return ValidatedView(
        field=value.field,
        revision=value.revision,
        value=value.value,
        keywords=None if value.keywords is None else list(value.keywords),
        source_candidate_id=value.source_candidate_id,
        decision_id=value.decision_id,
        validated_by=people[value.validated_by],
        validated_at=value.validated_at,
    )


def _candidate_view(
    candidate: Candidate, people: dict[UUID, PersonView], *, can_validate: bool
) -> CandidateView:
    return CandidateView(
        id=candidate.id,
        field=candidate.field,
        outcome=candidate.outcome,
        confidence=candidate.confidence,
        extracted_value=candidate.value,
        normalized_keywords=None if candidate.keywords is None else list(candidate.keywords),
        source=SourceView(
            submission_version_id=candidate.submission_version_id,
            version_number=candidate.version_number,
            processing_run_id=candidate.processing_run_id,
            page_number=candidate.page_number,
            start_offset=candidate.start_offset,
            end_offset=candidate.end_offset,
        ),
        extractor=ExtractorView(name=candidate.extractor_name, version=candidate.extractor_version),
        created_at=candidate.created_at,
        submitted=candidate.submitted,
        status=candidate.status,
        can_decide=can_validate and candidate.submitted and candidate.status == "PENDING",
        decision=None if candidate.decision is None else _decision_view(candidate.decision, people),
        superseded_by=candidate.superseded_by,
        superseded_at=candidate.superseded_at,
    )


def _submission_view(
    item: SubmissionMetadata,
    requirement: RequirementView,
    people: dict[UUID, PersonView],
    *,
    can_validate: bool,
) -> SubmissionMetadataView:
    def current(field: MetadataField) -> ValidatedView | None:
        value = item.current.get(field)
        return None if value is None else _validated_view(value, people)

    return SubmissionMetadataView(
        submission_id=item.submission_id,
        requirement=requirement,
        validated_document_title=current("TITLE"),
        validated_abstract=current("ABSTRACT"),
        validated_keywords=current("KEYWORDS"),
        history=[_validated_view(value, people) for value in item.history],
        candidates=[
            _candidate_view(candidate, people, can_validate=can_validate)
            for candidate in item.candidates
        ],
    )


@router.get("/research-works/{research_work_id}/metadata", response_model=WorkMetadataView)
def work_metadata_route(
    research_work_id: UUID, principal: Viewer, engine: EngineDependency
) -> WorkMetadataView:
    """Validated metadata per submission, and the candidates the caller may see."""
    with _transaction(engine, write=False) as connection:
        access = work_access(connection, principal, research_work_id, now=utc_now())
        if access is None:
            raise MetadataRuleError(404, "not_found", "Resource not found.")
        found = deliverables(connection, research_work_id)
        requirements = {
            item.id: RequirementView(code=item.requirement.code, label=item.requirement.label)
            for item in found.items
        }
        items = work_metadata(connection, access, list(requirements))
        people = _people(
            connection,
            [value.validated_by for item in items for value in item.history]
            + [
                candidate.decision.decided_by
                for item in items
                for candidate in item.candidates
                if candidate.decision is not None
            ],
        )
        can_validate = validation_refusal(access) is None
        return WorkMetadataView(
            research_work_id=research_work_id,
            registered_title=access.title,
            can_validate=can_validate,
            submissions=[
                _submission_view(
                    item, requirements[item.submission_id], people, can_validate=can_validate
                )
                for item in items
            ],
        )


@router.post(
    "/metadata-candidates/{candidate_id}/decisions",
    response_model=DecisionResponse,
    status_code=status.HTTP_201_CREATED,
)
def decide_route(
    candidate_id: UUID,
    body: DecisionRequest,
    principal: Viewer,
    engine: EngineDependency,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> DecisionResponse:
    """Accept, correct or reject one candidate; an exact retry returns the recorded decision."""
    given = normalized_input(
        body.decision,
        corrected_value=body.corrected_value,
        corrected_keywords=body.corrected_keywords,
        rationale=body.rationale,
    )
    with _transaction(engine, write=True) as connection:
        decision, validated, created = decide(
            connection,
            principal,
            candidate_id,
            given,
            idempotency_key=idempotency_key,
            now=utc_now(),
        )
        people = _people(
            connection,
            [decision.decided_by] + ([] if validated is None else [validated.validated_by]),
        )
        view = DecisionResponse(
            candidate_id=candidate_id,
            decision=_decision_view(decision, people),
            validated=None if validated is None else _validated_view(validated, people),
        )
    if not created:
        response.status_code = status.HTTP_200_OK
    return view
