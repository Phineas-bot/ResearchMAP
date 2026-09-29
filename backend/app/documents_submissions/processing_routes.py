"""Authorized processing status and retry API for exact submission versions."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime, timedelta
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request, Response, status
from pydantic import BaseModel
from sqlalchemy import Connection, Engine, select

from app.documents_submissions.processing import (
    ProcessingRuleError,
    ProcessingRun,
    ProcessingStatus,
    processing_run_row,
    queue_user_retry,
    retry_count,
    runs_for_version,
    safe_failure,
)
from app.documents_submissions.processing_settings import ProcessingSettings
from app.documents_submissions.routes import EngineDependency, IdempotencyKey, Viewer
from app.documents_submissions.tables import (
    document_processing_texts,
    extracted_references,
    extracted_sections,
)
from app.documents_submissions.versions import SubmissionRuleError, visible_version
from app.identity.public import utc_now
from app.research_knowledge.public import chunks_for_run
from app.system.problems import ApplicationProblem

router = APIRouter()


def _settings(request: Request) -> ProcessingSettings:
    return request.app.state.processing_settings


Settings = Annotated[ProcessingSettings, Depends(_settings)]


@contextmanager
def _transaction(engine: Engine, *, write: bool) -> Generator[Connection]:
    try:
        with engine.begin() if write else engine.connect() as connection:
            yield connection
    except (ProcessingRuleError, SubmissionRuleError) as error:
        raise ApplicationProblem(error.status, error.code, error.message, error.details) from error


class ProcessorView(BaseModel):
    name: str | None
    version: str | None
    configuration: dict[str, object]


class FailureView(BaseModel):
    code: str
    message: str
    retryable: bool


class ArtifactSummaryView(BaseModel):
    text_sha256: str | None
    page_count: int | None
    character_count: int | None
    section_count: int | None
    reference_count: int | None
    chunk_count: int | None
    active_for_retrieval: bool


class ProcessingRunView(BaseModel):
    id: UUID
    submission_version_id: UUID
    retry_of_run_id: UUID | None
    status: ProcessingStatus
    source_sha256: str
    processor: ProcessorView
    warnings: list[str]
    failure: FailureView | None
    artifacts: ArtifactSummaryView
    queued_at: datetime
    started_at: datetime | None
    completed_at: datetime | None
    can_retry: bool


class ProcessingSummaryView(BaseModel):
    submission_version_id: UUID
    current: ProcessingRunView | None
    runs: list[ProcessingRunView]


class EvidenceSpanView(BaseModel):
    ordinal: int
    text: str
    page_number: int | None
    start_offset: int
    end_offset: int
    validation_state: Literal["UNVERIFIED"]


class ChunkView(BaseModel):
    ordinal: int
    text: str
    text_sha256: str
    source_kind: Literal["pdf_page", "docx_character"]
    page_number: int | None
    start_offset: int
    end_offset: int


class ProcessingArtifactsView(BaseModel):
    processing_run_id: UUID
    normalized_text: str | None
    sections: list[EvidenceSpanView]
    references: list[EvidenceSpanView]
    chunks: list[ChunkView]


def _view(run: ProcessingRun, *, can_retry: bool = False) -> ProcessingRunView:
    failure = safe_failure(run.failure_code)
    return ProcessingRunView(
        id=run.id,
        submission_version_id=run.submission_version_id,
        retry_of_run_id=run.retry_of_run_id,
        status=run.effective_status,
        source_sha256=run.source_sha256,
        processor=ProcessorView(
            name=run.processor_name,
            version=run.processor_version,
            configuration=run.configuration,
        ),
        warnings=list(run.warnings),
        failure=(
            None
            if failure is None
            else FailureView(
                code=run.failure_code or "processing_failed",
                message=failure[0],
                retryable=failure[1],
            )
        ),
        artifacts=ArtifactSummaryView(
            text_sha256=run.text_sha256,
            page_count=run.page_count,
            character_count=run.character_count,
            section_count=run.section_count,
            reference_count=run.reference_count,
            chunk_count=run.chunk_count,
            active_for_retrieval=run.active_for_retrieval,
        ),
        queued_at=run.queued_at,
        started_at=run.started_at,
        completed_at=run.completed_at,
        can_retry=can_retry,
    )


@router.get(
    "/submission-versions/{version_id}/processing",
    response_model=ProcessingSummaryView,
)
def processing_summary_route(
    version_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    settings: Settings,
) -> ProcessingSummaryView:
    """Processing state under the exact source version's visibility policy."""
    with _transaction(engine, write=False) as connection:
        now = utc_now()
        _version, access = visible_version(connection, principal, version_id, now=now)
        runs = runs_for_version(connection, version_id)
        retries = retry_count(connection, version_id)
        active = any(run.status in {"QUEUED", "PROCESSING"} for run in runs)
        latest_retry = next((run for run in runs if run.retry_of_run_id is not None), None)
        cooled_down = latest_retry is None or now >= latest_retry.queued_at + timedelta(
            seconds=settings.retry_cooldown_seconds
        )
        views = [
            _view(
                run,
                can_retry=(
                    access.as_participant
                    and not active
                    and retries < settings.user_retry_limit
                    and cooled_down
                    and (
                        run.status == "PARTIAL"
                        or (run.status == "FAILED" and run.failure_retryable)
                    )
                ),
            )
            for run in runs
        ]
        return ProcessingSummaryView(
            submission_version_id=version_id,
            current=views[0] if views else None,
            runs=views,
        )


@router.get(
    "/processing-runs/{run_id}/artifacts",
    response_model=ProcessingArtifactsView,
)
def processing_artifacts_route(
    run_id: UUID, principal: Viewer, engine: EngineDependency
) -> ProcessingArtifactsView:
    """Inspect derived evidence under the exact source version's visibility policy."""
    with _transaction(engine, write=False) as connection:
        run = processing_run_row(connection, run_id)
        if run is None:
            raise ProcessingRuleError(404, "not_found", "Resource not found.")
        visible_version(connection, principal, run["submission_version_id"], now=utc_now())
        normalized_text = connection.execute(
            select(document_processing_texts.c.normalized_text).where(
                document_processing_texts.c.processing_run_id == run_id
            )
        ).scalar_one_or_none()
        section_rows = connection.execute(
            select(extracted_sections)
            .where(extracted_sections.c.processing_run_id == run_id)
            .order_by(extracted_sections.c.ordinal)
        ).mappings()
        reference_rows = connection.execute(
            select(extracted_references)
            .where(extracted_references.c.processing_run_id == run_id)
            .order_by(extracted_references.c.ordinal)
        ).mappings()
        chunks = chunks_for_run(connection, run_id)
        return ProcessingArtifactsView(
            processing_run_id=run_id,
            normalized_text=normalized_text,
            sections=[
                EvidenceSpanView(
                    ordinal=row["ordinal"],
                    text=row["title"],
                    page_number=row["page_number"],
                    start_offset=row["start_offset"],
                    end_offset=row["end_offset"],
                    validation_state=row["validation_state"],
                )
                for row in section_rows
            ],
            references=[
                EvidenceSpanView(
                    ordinal=row["ordinal"],
                    text=row["reference_text"],
                    page_number=row["page_number"],
                    start_offset=row["start_offset"],
                    end_offset=row["end_offset"],
                    validation_state=row["validation_state"],
                )
                for row in reference_rows
            ],
            chunks=[
                ChunkView(
                    ordinal=item.ordinal,
                    text=item.text,
                    text_sha256=item.text_sha256,
                    source_kind=item.source_kind,
                    page_number=item.page_number,
                    start_offset=item.start_offset,
                    end_offset=item.end_offset,
                )
                for item in chunks
            ],
        )


@router.post(
    "/processing-runs/{run_id}/retries",
    response_model=ProcessingRunView,
    status_code=status.HTTP_201_CREATED,
)
def retry_processing_route(
    run_id: UUID,
    principal: Viewer,
    engine: EngineDependency,
    settings: Settings,
    idempotency_key: IdempotencyKey,
    response: Response,
) -> ProcessingRunView:
    """Queue an authorized, bounded retry as a new immutable run."""
    with _transaction(engine, write=True) as connection:
        retry_id, created = queue_user_retry(
            connection,
            principal,
            run_id,
            idempotency_key=idempotency_key,
            now=utc_now(),
            retry_limit=settings.user_retry_limit,
            cooldown_seconds=settings.retry_cooldown_seconds,
            max_attempts=settings.automatic_attempts,
        )
        row = processing_run_row(connection, retry_id)
        assert row is not None
        run = next(
            item
            for item in runs_for_version(connection, row["submission_version_id"])
            if item.id == retry_id
        )
        view = _view(run)
    if not created:
        response.status_code = status.HTTP_200_OK
    return view


__all__ = ["router"]
