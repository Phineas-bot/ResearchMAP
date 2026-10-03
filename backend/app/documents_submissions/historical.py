"""Imported historical documents (RM-082).

A validated, approved historical record arrives with its original file already scanned
in the import staging area. It becomes the work's one immutable SubmissionVersion for
the historical-import template's "Historical document" requirement, bound at workflow
revision 0, since no workflow step submitted it. Only the scan-cleared event follows,
so processing, metadata suggestions and search run as for any version; no review case
is opened, because no submission step happened.
"""

import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import Connection, select

from app.documents_submissions.events import submission_version_scanned
from app.documents_submissions.requirements import materialize
from app.documents_submissions.storage import SubmissionFileStore, file_sha256
from app.documents_submissions.tables import (
    submission_bindings,
    submission_requirements,
    submission_version_scans,
    submission_versions,
    submissions,
)
from app.governance_audit.public import record_audit
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

HISTORICAL_REQUIREMENT = "HISTORICAL_DOCUMENT"
IMPORT_ACTION = "HISTORICAL_IMPORT"


class ImportedFileError(Exception):
    """The staged file is missing or no longer matches its checksum."""


@dataclass(frozen=True, slots=True)
class ImportedDocument:
    storage_id: str
    sha256: str
    size_bytes: int
    original_filename: str
    media_type: str
    scanner: str
    scanner_version: str
    scanned_at: datetime
    import_reference: str


def place_imported_file(
    store: SubmissionFileStore, staged: Path, *, storage_id: str, sha256: str
) -> None:
    """Copy a staged clean file into the clean submission area and verify it.

    A copy, not a move: if the commit then fails, the staged file is still there for a
    retry, and the unreferenced copy is removed by the usual storage reconciliation.
    """
    if not staged.is_file() or file_sha256(staged) != sha256:
        raise ImportedFileError("the staged file is missing or changed")
    target = store.path(storage_id, "clean")
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.import")
    shutil.copyfile(staged, temporary)
    temporary.replace(target)
    if file_sha256(target) != sha256:
        target.unlink(missing_ok=True)
        raise ImportedFileError("the copied file does not match its checksum")


def import_historical_version(
    connection: Connection,
    research_work_id: UUID,
    document: ImportedDocument,
    *,
    importer_id: UUID,
    now: datetime,
) -> UUID:
    """Record the imported document as the work's bound version, in the caller's
    transaction. The file must already be in the clean area (``place_imported_file``)."""
    materialize(connection, research_work_id, now=now)
    submission_id = connection.execute(
        select(submissions.c.id)
        .join(
            submission_requirements,
            submission_requirements.c.id == submissions.c.requirement_definition_id,
        )
        .where(
            submissions.c.research_work_id == research_work_id,
            submission_requirements.c.code == HISTORICAL_REQUIREMENT,
        )
    ).scalar_one()
    version_id = uuid4()
    connection.execute(
        submission_versions.insert().values(
            id=version_id,
            submission_id=submission_id,
            version_number=1,
            storage_id=document.storage_id,
            original_filename=document.original_filename,
            media_type=document.media_type,
            size_bytes=document.size_bytes,
            sha256=document.sha256,
            uploaded_by=importer_id,
            uploaded_at=now,
            idempotency_key=f"import:{document.import_reference}"[:100],
        )
    )
    # The staging scan is the version's scan: same file, same checksum, same scanner.
    connection.execute(
        submission_version_scans.insert().values(
            submission_version_id=version_id,
            status="CLEAN",
            scanner=document.scanner,
            scanner_version=document.scanner_version,
            finding=None,
            scanned_at=document.scanned_at,
        )
    )
    connection.execute(
        submission_bindings.insert().values(
            id=uuid4(),
            research_work_id=research_work_id,
            submission_id=submission_id,
            submission_version_id=version_id,
            workflow_revision=0,
            action=IMPORT_ACTION,
            bound_by=importer_id,
            bound_at=now,
        )
    )
    record_audit(
        connection,
        action="submission_version.imported",
        resource_type="submission_version",
        resource_id=version_id,
        actor_user_id=importer_id,
        actor_role="research_administrator",
        occurred_at=now,
        details={
            "research_work_id": str(research_work_id),
            "submission_id": str(submission_id),
            "import_reference": document.import_reference,
            "sha256": document.sha256,
            "media_type": document.media_type,
            "size_bytes": document.size_bytes,
            "scanner": document.scanner,
        },
    )
    current = current_correlation_id()
    append_outbox_event(
        connection,
        submission_version_scanned(
            clean=True,
            version_id=version_id,
            submission_id=submission_id,
            research_work_id=research_work_id,
            version_number=1,
            scanned_at=document.scanned_at,
            correlation_id=UUID(current) if current is not None else uuid4(),
        ),
        now=now,
    )
    return version_id


__all__ = [
    "HISTORICAL_REQUIREMENT",
    "ImportedDocument",
    "ImportedFileError",
    "import_historical_version",
    "place_imported_file",
]
