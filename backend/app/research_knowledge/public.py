"""Public projection boundary for exact-version document chunks."""

from dataclasses import dataclass
from datetime import datetime
from typing import Literal
from uuid import UUID, uuid4

from sqlalchemy import Connection, select
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.research_knowledge.tables import document_chunks


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    ordinal: int
    text: str
    text_sha256: str
    source_kind: Literal["pdf_page", "docx_character"]
    page_number: int | None
    start_offset: int
    end_offset: int


def project_document_chunks(
    connection: Connection,
    *,
    processing_run_id: UUID,
    submission_version_id: UUID,
    chunks: tuple[DocumentChunk, ...],
    chunking_version: str,
    active_for_retrieval: bool,
    now: datetime,
) -> None:
    """Idempotently store one run's rebuildable chunks.

    Callers decide whether the run is complete. Retrieval code must additionally apply
    the exact SubmissionVersion visibility policy; ``active_for_retrieval`` is not an
    authorization grant.
    """
    for chunk in chunks:
        connection.execute(
            postgres_insert(document_chunks)
            .values(
                id=uuid4(),
                processing_run_id=processing_run_id,
                submission_version_id=submission_version_id,
                ordinal=chunk.ordinal,
                text=chunk.text,
                text_sha256=chunk.text_sha256,
                source_kind=chunk.source_kind,
                page_number=chunk.page_number,
                start_offset=chunk.start_offset,
                end_offset=chunk.end_offset,
                chunking_version=chunking_version,
                active_for_retrieval=active_for_retrieval,
                created_at=now,
            )
            .on_conflict_do_nothing(index_elements=["processing_run_id", "ordinal"])
        )


def chunks_for_run(connection: Connection, run_id: UUID) -> list[DocumentChunk]:
    rows = connection.execute(
        select(document_chunks)
        .where(document_chunks.c.processing_run_id == run_id)
        .order_by(document_chunks.c.ordinal)
    ).mappings()
    return [
        DocumentChunk(
            ordinal=row["ordinal"],
            text=row["text"],
            text_sha256=row["text_sha256"],
            source_kind=row["source_kind"],
            page_number=row["page_number"],
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
        )
        for row in rows
    ]


__all__ = ["DocumentChunk", "chunks_for_run", "project_document_chunks"]
