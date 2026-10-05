"""Stage, validate, reconcile, approve and commit a historical pilot batch (RM-082).

Policy (V1 implementation policies §6, plan approved on issue #40):

- A Research Administrator stages a manifest and one file per record outside every
  authoritative table, resolves what validation reports, and commits.
- The owning Department Coordinator, or the Faculty Administrator of its faculty,
  approves the exact validation report; the person who staged the batch cannot.
- Commit creates authoritative records only for records that are valid under that
  report, in one transaction, and only while a fresh evaluation still has its digest.
- Nothing invents identities: every person resolves to an existing active account.
"""

import hashlib
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from sqlalchemy import Connection, RowMapping, select, update

from app.documents_submissions.public import (
    ImportedDocument,
    SubmissionFileStore,
    existing_version_checksums,
    file_sha256,
    import_historical_version,
    place_imported_file,
    processing_states,
)
from app.governance_audit.public import record_audit
from app.identity.public import (
    ActiveUser,
    Principal,
    active_users,
    active_users_by_email,
    display_names,
)
from app.imports.manifest import (
    SCHEMA_VERSION,
    ManifestRecord,
    ManifestRejected,
    manifest_sha256,
    normalized_title,
    parse_manifest,
)
from app.imports.tables import (
    import_approvals,
    import_batches,
    import_reconciliations,
    import_records,
)
from app.integrations.public import MalwareScanner
from app.organization.public import DepartmentRef, get_department
from app.research_knowledge.public import (
    active_research_areas,
    projection_states,
    record_imported_areas,
)
from app.research_lifecycle.public import (
    ImportedWork,
    department_work_titles,
    import_research_work,
)
from app.system.observability import current_correlation_id
from app.system.work import NonRetryableJobError, enqueue_job

SCAN_JOB = "imports.scan_staged_file"
ADMIN_ROLE = "research_administrator"
APPROVER_ROLES = ("department_coordinator", "faculty_administrator")
CLOSED_STATES = ("COMMITTED", "SUPERSEDED")

Kind = Literal["PERSON", "RESEARCH_AREA", "DUPLICATE", "RECORD"]
DUPLICATE_SUBJECTS = ("document", "title", "batch_document", "batch_title")


class ImportRuleError(Exception):
    def __init__(
        self,
        kind: Literal["not_found", "forbidden", "conflict", "invalid"],
        code: str,
        message: str,
        details: Mapping[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message
        self.details = dict(details or {})


def _not_found() -> ImportRuleError:
    return ImportRuleError("not_found", "not_found", "Resource not found.")


def _invalid(field_name: str, message: str) -> ImportRuleError:
    return ImportRuleError(
        "invalid",
        "import_request_invalid",
        "The request contains invalid fields.",
        {"field_errors": [{"field": field_name, "message": message}]},
    )


def _closed() -> ImportRuleError:
    return ImportRuleError(
        "conflict",
        "import_batch_closed",
        "This batch is committed, so its records can no longer change.",
    )


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(encoded.encode()).hexdigest()


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


# Who may do what


def _role(principal: Principal) -> str | None:
    return None if principal.active_role is None else principal.active_role.role_code


def is_administrator(principal: Principal) -> bool:
    return _role(principal) == ADMIN_ROLE


def approver_role(principal: Principal, department: DepartmentRef) -> str | None:
    """The approving role the principal acts in for this department, if any."""
    role = principal.active_role
    if role is None or role.role_code not in APPROVER_ROLES:
        return None
    covered = (
        role.scope.covers(faculty_id=department.faculty_id, department_id=department.id)
        if role.role_code == "department_coordinator"
        else role.scope.covers(faculty_id=department.faculty_id, department_id=None)
    )
    return role.role_code if covered else None


def _require_administrator(principal: Principal) -> None:
    if not is_administrator(principal):
        raise ImportRuleError(
            "forbidden",
            "import_not_permitted",
            "Only a Research Administrator can stage, reconcile or commit an import.",
        )


# Batches and records


@dataclass(frozen=True, slots=True)
class Batch:
    id: UUID
    department: DepartmentRef
    label: str
    schema_version: str
    manifest_sha256: str
    record_count: int
    state: str
    validation_digest: str | None
    validated_at: datetime | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    committed_by: UUID | None
    committed_at: datetime | None
    superseded_by: UUID | None
    superseded_at: datetime | None
    supersession_rationale: str | None


def _batch(connection: Connection, row: RowMapping) -> Batch:
    department = get_department(connection, row["department_id"])
    assert department is not None
    return Batch(
        id=row["id"],
        department=department,
        label=row["label"],
        schema_version=row["schema_version"],
        manifest_sha256=row["manifest_sha256"],
        record_count=row["record_count"],
        state=row["state"],
        validation_digest=row["validation_digest"],
        validated_at=row["validated_at"],
        created_by=row["created_by"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        committed_by=row["committed_by"],
        committed_at=row["committed_at"],
        superseded_by=row["superseded_by"],
        superseded_at=row["superseded_at"],
        supersession_rationale=row["supersession_rationale"],
    )


def _load_batch(connection: Connection, batch_id: UUID, *, lock: bool = False) -> Batch | None:
    statement = select(import_batches).where(import_batches.c.id == batch_id)
    if lock:
        statement = statement.with_for_update()
    row = connection.execute(statement).mappings().first()
    return None if row is None else _batch(connection, row)


def visible_batch(
    connection: Connection, principal: Principal, batch_id: UUID, *, lock: bool = False
) -> Batch:
    """The batch for its administrators and approvers; ``404`` for everyone else."""
    batch = _load_batch(connection, batch_id, lock=lock)
    if batch is None or not (
        is_administrator(principal) or approver_role(principal, batch.department) is not None
    ):
        raise _not_found()
    return batch


def _records(connection: Connection, batch_id: UUID) -> list[RowMapping]:
    return list(
        connection.execute(
            select(import_records)
            .where(import_records.c.batch_id == batch_id)
            .order_by(import_records.c.ordinal)
        ).mappings()
    )


def _reopen(connection: Connection, batch: Batch, *, now: datetime) -> None:
    """Any change before commit sends the batch back to validation."""
    connection.execute(
        update(import_batches)
        .where(import_batches.c.id == batch.id)
        .values(state="STAGED", updated_at=now)
    )


def _audit(
    connection: Connection,
    principal: Principal | None,
    action: str,
    batch_id: UUID,
    *,
    now: datetime,
    details: Mapping[str, Any],
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="import_batch",
        resource_id=batch_id,
        actor_user_id=None if principal is None else principal.user_id,
        actor_role=None if principal is None else _role(principal),
        occurred_at=now,
        details=details,
    )


def create_batch(
    connection: Connection,
    principal: Principal,
    *,
    department_id: UUID,
    label: str,
    manifest: Any,
    idempotency_key: str,
    now: datetime,
) -> tuple[UUID, bool]:
    """Stage a manifest. Its records become PENDING rows; nothing authoritative changes."""
    _require_administrator(principal)
    cleaned = " ".join(label.split())
    if not 3 <= len(cleaned) <= 200:
        raise _invalid("body.label", "Name the batch in 3 to 200 characters.")
    department = get_department(connection, department_id)
    if department is None or department.status != "active":
        # RM-095: a deactivated department takes no new import batches.
        raise _invalid("body.department_id", "Choose an existing, active department.")
    try:
        parsed = parse_manifest(manifest)
    except ManifestRejected as error:
        raise ImportRuleError(
            "invalid",
            "import_manifest_invalid",
            "The manifest is not a valid researchmap-import-v1 document.",
            {"field_errors": error.errors},
        ) from error
    digest = manifest_sha256(manifest)
    keyed = (
        connection.execute(
            select(import_batches).where(
                import_batches.c.created_by == principal.user_id,
                import_batches.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is not None:
        if keyed["manifest_sha256"] != digest or keyed["department_id"] != department_id:
            raise ImportRuleError(
                "conflict",
                "idempotency_key_reused",
                "This idempotency key was already used for another batch.",
            )
        return keyed["id"], False
    batch_id = uuid4()
    connection.execute(
        import_batches.insert().values(
            id=batch_id,
            department_id=department_id,
            label=cleaned,
            schema_version=SCHEMA_VERSION,
            manifest_sha256=digest,
            record_count=len(parsed.records),
            state="STAGED",
            created_by=principal.user_id,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
    )
    connection.execute(
        import_records.insert(),
        [
            {
                "id": uuid4(),
                "batch_id": batch_id,
                "ordinal": ordinal,
                "source_id": record.source_id,
                "payload": record.model_dump(mode="json"),
                "status": "PENDING",
                "issues": [],
                "declared_sha256": record.document.sha256,
                "declared_filename": record.document.filename,
                "scan_status": "MISSING",
            }
            for ordinal, record in enumerate(parsed.records, start=1)
        ],
    )
    _audit(
        connection,
        principal,
        "import_batch.staged",
        batch_id,
        now=now,
        details={
            "department_id": str(department_id),
            "schema_version": SCHEMA_VERSION,
            "manifest_sha256": digest,
            "record_count": len(parsed.records),
        },
    )
    return batch_id, True


def _record_for_change(
    connection: Connection, principal: Principal, record_id: UUID
) -> tuple[Batch, RowMapping]:
    _require_administrator(principal)
    row = (
        connection.execute(select(import_records).where(import_records.c.id == record_id))
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    batch = visible_batch(connection, principal, row["batch_id"], lock=True)
    if batch.state in CLOSED_STATES:
        raise _closed()
    locked = (
        connection.execute(
            select(import_records).where(import_records.c.id == record_id).with_for_update()
        )
        .mappings()
        .one()
    )
    return batch, locked


def check_file_target(connection: Connection, principal: Principal, record_id: UUID) -> str:
    """Before receiving a file: the record exists, may change, and declares this checksum."""
    _, row = _record_for_change(connection, principal, record_id)
    return str(row["declared_sha256"])


def stage_file(
    connection: Connection,
    principal: Principal,
    record_id: UUID,
    *,
    storage_id: str,
    sha256: str,
    size: int,
    filename: str,
    media_type: str,
    now: datetime,
) -> str | None:
    """Attach a received file to a record and queue its scan; returns the replaced file's
    storage id, for the caller to remove once this commits."""
    batch, row = _record_for_change(connection, principal, record_id)
    if sha256 != row["declared_sha256"]:
        message = "This file's SHA-256 differs from the one the manifest declares."
        raise ImportRuleError(
            "invalid",
            "checksum_mismatch",
            message,
            {"field_errors": [{"field": "file", "message": message}]},
        )
    connection.execute(
        update(import_records)
        .where(import_records.c.id == record_id)
        .values(
            storage_id=storage_id,
            file_sha256=sha256,
            file_size=size,
            media_type=media_type,
            scan_status="PENDING_SCAN",
            scanner=None,
            scanner_version=None,
            scan_finding=None,
            scanned_at=None,
            status="PENDING",
        )
    )
    _reopen(connection, batch, now=now)
    enqueue_job(
        connection,
        kind=SCAN_JOB,
        payload={"import_record_id": str(record_id), "storage_id": storage_id},
        idempotency_key=f"imports-scan:{storage_id}",
        correlation_id=_correlation_id(),
        now=now,
        max_attempts=5,
    )
    _audit(
        connection,
        principal,
        "import_record.file_staged",
        batch.id,
        now=now,
        details={
            "import_record_id": str(record_id),
            "source_id": row["source_id"],
            "sha256": sha256,
            "size_bytes": size,
            "media_type": media_type,
            "filename": filename[:255],
        },
    )
    return row["storage_id"]


def scan_staged_file(
    connection: Connection,
    store: SubmissionFileStore,
    scanner: MalwareScanner,
    record_id: UUID,
    storage_id: str,
    *,
    now: datetime,
) -> None:
    """Scan one staged file; clean files move to the staging store's clean area."""
    row = (
        connection.execute(
            select(import_records).where(import_records.c.id == record_id).with_for_update()
        )
        .mappings()
        .first()
    )
    if row is None or row["storage_id"] != storage_id or row["scan_status"] != "PENDING_SCAN":
        return
    path = store.locate(storage_id)
    if path is None:
        raise NonRetryableJobError("the staged file is missing")
    if file_sha256(path) != row["file_sha256"]:
        raise NonRetryableJobError("the staged file does not match its checksum")
    # ScannerUnavailable propagates: the job retries and the file stays pending.
    verdict = scanner.scan(path)
    clean = verdict.outcome == "clean"
    if clean:
        store.promote(storage_id)
    connection.execute(
        update(import_records)
        .where(import_records.c.id == record_id)
        .values(
            scan_status="CLEAN" if clean else "INFECTED",
            scanner=scanner.name,
            scanner_version=verdict.scanner_version[:200],
            scan_finding=verdict.finding,
            scanned_at=now,
        )
    )


# Reconciliation


def reconcile(
    connection: Connection,
    principal: Principal,
    record_id: UUID,
    *,
    kind: Kind,
    subject: str,
    decision: str,
    target_id: UUID | None,
    rationale: str | None,
    now: datetime,
) -> UUID:
    """Record one decision about a record. The newest decision for a subject wins."""
    batch, row = _record_for_change(connection, principal, record_id)
    payload = ManifestRecord.model_validate(row["payload"])
    cleaned = None if rationale is None else " ".join(rationale.split()) or None
    subject = subject.strip()
    if kind == "PERSON":
        emails = {person.email for person in _people(payload)}
        if decision != "MAPPED" or subject.lower() not in emails or target_id is None:
            raise _invalid("body.subject", "Map one of this record's people to an account.")
        if target_id not in active_users(connection, [target_id]):
            raise _invalid("body.target_id", "Choose an existing active account.")
        subject = subject.lower()
    elif kind == "RESEARCH_AREA":
        if decision != "MAPPED" or subject not in payload.research_areas or target_id is None:
            raise _invalid("body.subject", "Map one of this record's research areas.")
        if target_id not in {area.id for area in active_research_areas(connection)}:
            raise _invalid("body.target_id", "Choose an active research area.")
    elif kind == "DUPLICATE":
        if decision != "NOT_DUPLICATE" or subject not in DUPLICATE_SUBJECTS or target_id:
            raise _invalid("body.subject", "Confirm one reported possible duplicate.")
        if cleaned is None or not 10 <= len(cleaned) <= 2000:
            raise _invalid("body.rationale", "Explain why it isn't a duplicate (10 to 2,000).")
    else:
        if decision not in {"EXCLUDED", "INCLUDED"} or subject != "record" or target_id:
            raise _invalid("body.decision", "Exclude or include the record.")
        if decision == "EXCLUDED" and (cleaned is None or not 10 <= len(cleaned) <= 2000):
            raise _invalid("body.rationale", "Explain the exclusion (10 to 2,000 characters).")
    reconciliation_id = uuid4()
    connection.execute(
        import_reconciliations.insert().values(
            id=reconciliation_id,
            record_id=record_id,
            kind=kind,
            subject=subject,
            decision=decision,
            target_id=target_id,
            rationale=cleaned,
            decided_by=principal.user_id,
            decided_at=now,
        )
    )
    _reopen(connection, batch, now=now)
    _audit(
        connection,
        principal,
        "import_record.reconciled",
        batch.id,
        now=now,
        details={
            "import_record_id": str(record_id),
            "source_id": row["source_id"],
            "kind": kind,
            "decision": decision,
            "target_id": None if target_id is None else str(target_id),
        },
    )
    return reconciliation_id


@dataclass(frozen=True, slots=True)
class Reconciliation:
    id: UUID
    record_id: UUID
    kind: str
    subject: str
    decision: str
    target_id: UUID | None
    rationale: str | None
    decided_by: UUID
    decided_at: datetime


def _reconciliations(
    connection: Connection, record_ids: Sequence[UUID]
) -> dict[UUID, list[Reconciliation]]:
    found: dict[UUID, list[Reconciliation]] = {record_id: [] for record_id in record_ids}
    if not record_ids:
        return found
    for row in connection.execute(
        select(import_reconciliations)
        .where(import_reconciliations.c.record_id.in_(list(record_ids)))
        .order_by(import_reconciliations.c.decided_at, import_reconciliations.c.id)
    ).mappings():
        found[row["record_id"]].append(
            Reconciliation(
                id=row["id"],
                record_id=row["record_id"],
                kind=row["kind"],
                subject=row["subject"],
                decision=row["decision"],
                target_id=row["target_id"],
                rationale=row["rationale"],
                decided_by=row["decided_by"],
                decided_at=row["decided_at"],
            )
        )
    return found


def _in_force(items: Sequence[Reconciliation]) -> dict[tuple[str, str], Reconciliation]:
    """The newest decision per kind and subject; items are oldest first."""
    current: dict[tuple[str, str], Reconciliation] = {}
    for item in items:
        current[(item.kind, item.subject)] = item
    return current


# Evaluation: the deterministic validation report


@dataclass(frozen=True, slots=True)
class Issue:
    code: str
    field: str
    subject: str | None
    message: str

    def as_json(self) -> dict[str, str | None]:
        return {
            "code": self.code,
            "field": self.field,
            "subject": self.subject,
            "message": self.message,
        }


@dataclass(frozen=True, slots=True)
class Resolution:
    lead: UUID | None
    co_researchers: tuple[UUID | None, ...]
    supervisor: UUID | None
    research_areas: tuple[UUID | None, ...]


@dataclass(frozen=True, slots=True)
class Evaluation:
    record_id: UUID
    ordinal: int
    source_id: str
    status: Literal["VALID", "BLOCKED", "EXCLUDED"]
    issues: tuple[Issue, ...]
    resolution: Resolution


@dataclass(frozen=True, slots=True)
class Report:
    evaluations: tuple[Evaluation, ...]
    digest: str


@dataclass(frozen=True, slots=True)
class _PersonRef:
    email: str
    field: str


def _people(record: ManifestRecord) -> list[_PersonRef]:
    found = [_PersonRef(record.lead.email, "lead")]
    found += [
        _PersonRef(person.email, f"co_researchers.{index}")
        for index, person in enumerate(record.co_researchers)
    ]
    if record.supervisor is not None:
        found.append(_PersonRef(record.supervisor.email, "supervisor"))
    return found


def evaluate(connection: Connection, batch: Batch) -> Report:
    """Evaluate every record against current data and decisions.

    The same manifest, files, decisions and existing records always give the same report
    and digest, which is what an approver approves and what commit checks again.
    """
    rows = _records(connection, batch.id)
    payloads = {row["id"]: ManifestRecord.model_validate(row["payload"]) for row in rows}
    decisions = _reconciliations(connection, [row["id"] for row in rows])
    in_force = {record_id: _in_force(items) for record_id, items in decisions.items()}
    by_email = active_users_by_email(
        connection, [person.email for record in payloads.values() for person in _people(record)]
    )
    mapped_ids = [
        item.target_id
        for current in in_force.values()
        for item in current.values()
        if item.kind == "PERSON" and item.target_id is not None
    ]
    mapped_users = active_users(connection, mapped_ids)
    areas = active_research_areas(connection)
    area_ids = {area.id for area in areas}
    area_by_name = {" ".join(area.name.split()).casefold(): area.id for area in areas}
    existing_checksums = existing_version_checksums(
        connection, [str(row["declared_sha256"]) for row in rows]
    )
    existing_titles = {
        normalized_title(work.title)
        for work in department_work_titles(connection, batch.department.id)
        if work.import_reference is None or not work.import_reference.startswith(f"{batch.id}:")
    }

    def excluded(record_id: UUID) -> bool:
        decision = in_force[record_id].get(("RECORD", "record"))
        return decision is not None and decision.decision == "EXCLUDED"

    included = [row for row in rows if not excluded(row["id"])]
    checksum_counts = Counter(str(row["declared_sha256"]) for row in included)
    title_counts = Counter(
        (normalized_title(payloads[row["id"]].title), payloads[row["id"]].academic_year)
        for row in included
    )

    evaluations: list[Evaluation] = []
    for row in rows:
        record = payloads[row["id"]]
        current = in_force[row["id"]]
        if excluded(row["id"]):
            evaluations.append(
                Evaluation(
                    row["id"],
                    row["ordinal"],
                    row["source_id"],
                    "EXCLUDED",
                    (),
                    Resolution(None, (), None, ()),
                )
            )
            continue
        issues: list[Issue] = []
        scan = row["scan_status"]
        if scan == "MISSING":
            issues.append(Issue("FILE_MISSING", "document", None, "Upload the record's file."))
        elif scan == "PENDING_SCAN":
            issues.append(
                Issue("FILE_PENDING_SCAN", "document", None, "The file's malware scan is pending.")
            )
        elif scan == "INFECTED":
            issues.append(
                Issue("FILE_INFECTED", "document", None, "The malware scan rejected this file.")
            )
        elif row["file_sha256"] != row["declared_sha256"]:
            issues.append(
                Issue(
                    "FILE_CHECKSUM_MISMATCH",
                    "document",
                    None,
                    "The staged file differs from the declared checksum.",
                )
            )

        def resolve(
            person: _PersonRef, current: Mapping[tuple[str, str], Reconciliation] = current
        ) -> UUID | None:
            decision = current.get(("PERSON", person.email))
            if decision is not None and decision.target_id in mapped_users:
                return decision.target_id
            user: ActiveUser | None = by_email.get(person.email)
            return None if user is None else user.id

        resolved: dict[str, UUID | None] = {}
        for person in _people(record):
            resolved[person.field] = user_id = resolve(person)
            if user_id is None:
                issues.append(
                    Issue(
                        "PERSON_UNRESOLVED",
                        person.field,
                        person.email,
                        f"No active account matches {person.email}. Map the person to an "
                        "existing account; imports never create accounts.",
                    )
                )
        participants = [resolved["lead"]] + [
            resolved[f"co_researchers.{index}"] for index in range(len(record.co_researchers))
        ]
        known = [user_id for user_id in participants if user_id is not None]
        if len(set(known)) != len(known) or (
            resolved.get("supervisor") is not None and resolved["supervisor"] in known
        ):
            issues.append(
                Issue(
                    "PERSON_CONFLICT",
                    "lead",
                    None,
                    "One account holds two roles on this record. Map each person to "
                    "a different account.",
                )
            )
        area_resolution: list[UUID | None] = []
        for index, label in enumerate(record.research_areas):
            decision = current.get(("RESEARCH_AREA", label))
            area_id = (
                decision.target_id
                if decision is not None and decision.target_id in area_ids
                else area_by_name.get(" ".join(label.split()).casefold())
            )
            area_resolution.append(area_id)
            if area_id is None:
                issues.append(
                    Issue(
                        "AREA_UNRESOLVED",
                        f"research_areas.{index}",
                        label,
                        f"“{label}” is not an active research area. Map it to one.",
                    )
                )

        def unresolved_duplicate(
            subject: str, current: Mapping[tuple[str, str], Reconciliation] = current
        ) -> bool:
            return ("DUPLICATE", subject) not in current

        title_key = normalized_title(record.title)
        if row["declared_sha256"] in existing_checksums and unresolved_duplicate("document"):
            issues.append(
                Issue(
                    "EXISTING_DOCUMENT",
                    "document",
                    "document",
                    "A version with this exact file already exists in ResearchMAP.",
                )
            )
        if title_key in existing_titles and unresolved_duplicate("title"):
            issues.append(
                Issue(
                    "EXISTING_TITLE",
                    "title",
                    "title",
                    "The department already has research with this title.",
                )
            )
        if checksum_counts[str(row["declared_sha256"])] > 1 and unresolved_duplicate(
            "batch_document"
        ):
            issues.append(
                Issue(
                    "DUPLICATE_DOCUMENT_IN_BATCH",
                    "document",
                    "batch_document",
                    "Another record in this batch declares the same file.",
                )
            )
        if title_counts[(title_key, record.academic_year)] > 1 and unresolved_duplicate(
            "batch_title"
        ):
            issues.append(
                Issue(
                    "DUPLICATE_TITLE_IN_BATCH",
                    "title",
                    "batch_title",
                    "Another record in this batch has this title and academic year.",
                )
            )
        evaluations.append(
            Evaluation(
                record_id=row["id"],
                ordinal=row["ordinal"],
                source_id=row["source_id"],
                status="BLOCKED" if issues else "VALID",
                issues=tuple(issues),
                resolution=Resolution(
                    lead=resolved["lead"],
                    co_researchers=tuple(participants[1:]),
                    supervisor=resolved.get("supervisor"),
                    research_areas=tuple(area_resolution),
                ),
            )
        )
    digest = _digest(
        {
            "batch": str(batch.id),
            "department": str(batch.department.id),
            "manifest": batch.manifest_sha256,
            "records": [
                {
                    "ordinal": item.ordinal,
                    "source_id": item.source_id,
                    "status": item.status,
                    "issues": [issue.as_json() for issue in item.issues],
                    "file_sha256": rows[index]["file_sha256"],
                    "resolution": {
                        "lead": item.resolution.lead,
                        "co_researchers": list(item.resolution.co_researchers),
                        "supervisor": item.resolution.supervisor,
                        "research_areas": list(item.resolution.research_areas),
                    },
                }
                for index, item in enumerate(evaluations)
            ],
        }
    )
    return Report(tuple(evaluations), digest)


def validate(
    connection: Connection, principal: Principal, batch_id: UUID, *, now: datetime
) -> None:
    """Record the current evaluation as the batch's validation report."""
    _require_administrator(principal)
    batch = visible_batch(connection, principal, batch_id, lock=True)
    if batch.state in CLOSED_STATES:
        raise _closed()
    report = evaluate(connection, batch)
    for item in report.evaluations:
        connection.execute(
            update(import_records)
            .where(import_records.c.id == item.record_id)
            .values(status=item.status, issues=[issue.as_json() for issue in item.issues])
        )
    connection.execute(
        update(import_batches)
        .where(import_batches.c.id == batch.id)
        .values(
            state="VALIDATED",
            validation_digest=report.digest,
            validated_at=now,
            updated_at=now,
        )
    )
    counts = Counter(item.status for item in report.evaluations)
    _audit(
        connection,
        principal,
        "import_batch.validated",
        batch.id,
        now=now,
        details={
            "validation_digest": report.digest,
            "valid": counts["VALID"],
            "blocked": counts["BLOCKED"],
            "excluded": counts["EXCLUDED"],
        },
    )


# Approval


def decide(
    connection: Connection,
    principal: Principal,
    batch_id: UUID,
    *,
    outcome: Literal["APPROVED", "REJECTED"],
    rationale: str,
    idempotency_key: str,
    now: datetime,
) -> bool:
    """Approve or reject the exact validation report; returns whether it is new."""
    batch = visible_batch(connection, principal, batch_id, lock=True)
    role = approver_role(principal, batch.department)
    if role is None or batch.created_by == principal.user_id:
        raise ImportRuleError(
            "forbidden",
            "import_approval_not_permitted",
            "Only the owning department's coordinator or the faculty's administrator, "
            "and not the person who staged the batch, can decide on it.",
        )
    cleaned = " ".join(rationale.split())
    if not 10 <= len(cleaned) <= 2000:
        raise _invalid("body.rationale", "Explain the decision in 10 to 2,000 characters.")
    keyed = (
        connection.execute(
            select(import_approvals).where(
                import_approvals.c.decided_by == principal.user_id,
                import_approvals.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if keyed is not None:
        if (
            keyed["batch_id"] != batch.id
            or keyed["outcome"] != outcome
            or keyed["rationale"] != cleaned
        ):
            raise ImportRuleError(
                "conflict",
                "idempotency_key_reused",
                "This idempotency key was already used for another decision.",
            )
        return False
    if batch.state != "VALIDATED" or batch.validation_digest is None:
        raise ImportRuleError(
            "conflict",
            "import_batch_not_validated",
            "The batch changed or hasn't been validated since. Ask for it to be validated.",
        )
    statuses = Counter(row["status"] for row in _records(connection, batch.id))
    if outcome == "APPROVED" and (
        statuses["BLOCKED"] or statuses["PENDING"] or not statuses["VALID"]
    ):
        raise ImportRuleError(
            "conflict",
            "import_batch_blocked",
            "Every record must be valid or excluded, with at least one valid, before approval.",
        )
    connection.execute(
        import_approvals.insert().values(
            id=uuid4(),
            batch_id=batch.id,
            outcome=outcome,
            rationale=cleaned,
            validation_digest=batch.validation_digest,
            decided_by=principal.user_id,
            decided_as_role=role,
            idempotency_key=idempotency_key,
            decided_at=now,
        )
    )
    connection.execute(
        update(import_batches)
        .where(import_batches.c.id == batch.id)
        .values(state=outcome, updated_at=now)
    )
    _audit(
        connection,
        principal,
        "import_batch.approved" if outcome == "APPROVED" else "import_batch.rejected",
        batch.id,
        now=now,
        details={"validation_digest": batch.validation_digest, "valid": statuses["VALID"]},
    )
    return True


@dataclass(frozen=True, slots=True)
class Approval:
    outcome: str
    rationale: str
    validation_digest: str
    decided_by: UUID
    decided_as_role: str
    decided_at: datetime


def latest_approval(connection: Connection, batch_id: UUID) -> Approval | None:
    row = (
        connection.execute(
            select(import_approvals)
            .where(import_approvals.c.batch_id == batch_id)
            .order_by(import_approvals.c.decided_at.desc(), import_approvals.c.id.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return Approval(
        outcome=row["outcome"],
        rationale=row["rationale"],
        validation_digest=row["validation_digest"],
        decided_by=row["decided_by"],
        decided_as_role=row["decided_as_role"],
        decided_at=row["decided_at"],
    )


# Commit


def _import_storage_id(record_id: UUID) -> str:
    """Deterministic, so a retried commit writes the same clean file, never a second."""
    return uuid5(NAMESPACE_URL, f"researchmap:import:{record_id}").hex


def commit(
    connection: Connection,
    principal: Principal,
    batch_id: UUID,
    *,
    staging: SubmissionFileStore,
    submissions: SubmissionFileStore,
    now: datetime,
) -> bool:
    """Create the authoritative records in the caller's single transaction.

    Returns False when the batch was already committed (a retry). Any failure rolls
    back everything; the staged files stay for the next attempt.
    """
    _require_administrator(principal)
    batch = visible_batch(connection, principal, batch_id, lock=True)
    if batch.state in CLOSED_STATES:
        return False
    approval = latest_approval(connection, batch.id)
    if (
        batch.state != "APPROVED"
        or approval is None
        or approval.outcome != "APPROVED"
        or approval.validation_digest != batch.validation_digest
    ):
        raise ImportRuleError(
            "conflict",
            "import_batch_not_approved",
            "Only an approved batch can be committed.",
        )
    report = evaluate(connection, batch)
    if report.digest != approval.validation_digest:
        raise ImportRuleError(
            "conflict",
            "import_batch_changed",
            "The records or the data they are checked against changed since approval. "
            "Validate the batch again and ask for a new approval.",
        )
    rows = {row["id"]: row for row in _records(connection, batch.id)}
    created = 0
    for item in report.evaluations:
        if item.status != "VALID":
            continue
        row = rows[item.record_id]
        record = ManifestRecord.model_validate(row["payload"])
        resolution = item.resolution
        assert resolution.lead is not None
        staged = staging.path(str(row["storage_id"]), "clean")
        storage_id = _import_storage_id(item.record_id)
        place_imported_file(
            submissions, Path(staged), storage_id=storage_id, sha256=str(row["file_sha256"])
        )
        reference = f"{batch.id}:{item.source_id}"
        work_id = import_research_work(
            connection,
            ImportedWork(
                import_reference=reference,
                research_type=record.research_type,
                title=record.title,
                department_id=batch.department.id,
                owner_user_id=resolution.lead,
                status=record.status,
                co_researcher_ids=tuple(
                    user_id for user_id in resolution.co_researchers if user_id is not None
                ),
                supervisor_id=resolution.supervisor,
            ),
            importer_id=principal.user_id,
            now=now,
        )
        version_id = import_historical_version(
            connection,
            work_id,
            ImportedDocument(
                storage_id=storage_id,
                sha256=str(row["file_sha256"]),
                size_bytes=int(row["file_size"]),
                original_filename=record.document.filename,
                media_type=str(row["media_type"]),
                scanner=str(row["scanner"]),
                scanner_version=str(row["scanner_version"]),
                scanned_at=row["scanned_at"],
                import_reference=reference,
            ),
            importer_id=principal.user_id,
            now=now,
        )
        record_imported_areas(
            connection,
            work_id,
            [area_id for area_id in resolution.research_areas if area_id is not None],
            validated_by=approval.decided_by,
            source_record_id=item.record_id,
            now=now,
        )
        connection.execute(
            update(import_records)
            .where(import_records.c.id == item.record_id)
            .values(
                status="COMMITTED",
                research_work_id=work_id,
                submission_version_id=version_id,
                committed_at=now,
            )
        )
        created += 1
    connection.execute(
        update(import_batches)
        .where(import_batches.c.id == batch.id)
        .values(state="COMMITTED", committed_by=principal.user_id, committed_at=now, updated_at=now)
    )
    _audit(
        connection,
        principal,
        "import_batch.committed",
        batch.id,
        now=now,
        details={
            "validation_digest": report.digest,
            "approved_by": str(approval.decided_by),
            "committed_records": created,
            "excluded_records": sum(item.status == "EXCLUDED" for item in report.evaluations),
        },
    )
    return True


def supersede(
    connection: Connection,
    principal: Principal,
    batch_id: UUID,
    *,
    rationale: str,
    now: datetime,
) -> None:
    """The production compensating step: mark a committed batch superseded.

    Nothing is deleted. Its records stay and are corrected through normal workflows.
    """
    _require_administrator(principal)
    batch = visible_batch(connection, principal, batch_id, lock=True)
    if batch.state != "COMMITTED":
        raise ImportRuleError(
            "conflict", "import_batch_not_committed", "Only a committed batch can be superseded."
        )
    cleaned = " ".join(rationale.split())
    if not 10 <= len(cleaned) <= 2000:
        raise _invalid("body.rationale", "Explain why in 10 to 2,000 characters.")
    connection.execute(
        update(import_batches)
        .where(import_batches.c.id == batch.id)
        .values(
            state="SUPERSEDED",
            superseded_by=principal.user_id,
            superseded_at=now,
            supersession_rationale=cleaned,
            updated_at=now,
        )
    )
    _audit(
        connection,
        principal,
        "import_batch.superseded",
        batch.id,
        now=now,
        details={"rationale_length": len(cleaned)},
    )


# Views


@dataclass(frozen=True, slots=True)
class RecordView:
    id: UUID
    ordinal: int
    source_id: str
    payload: ManifestRecord
    status: str
    issues: list[dict[str, Any]]
    scan_status: str
    file_sha256: str | None
    file_size: int | None
    media_type: str | None
    scanned_at: datetime | None
    scan_finding: str | None
    reconciliations: list[Reconciliation]
    research_work_id: UUID | None
    submission_version_id: UUID | None
    resolution: Resolution | None = None
    processing: str | None = None
    search: str | None = None
    graph: str | None = None


@dataclass(frozen=True, slots=True)
class BatchDetail:
    batch: Batch
    records: list[RecordView]
    approval: Approval | None
    people: dict[UUID, str] = field(default_factory=dict[UUID, str])
    areas: dict[UUID, str] = field(default_factory=dict[UUID, str])


def batch_detail(connection: Connection, principal: Principal, batch_id: UUID) -> BatchDetail:
    batch = visible_batch(connection, principal, batch_id)
    rows = _records(connection, batch.id)
    decisions = _reconciliations(connection, [row["id"] for row in rows])
    work_ids = [row["research_work_id"] for row in rows if row["research_work_id"] is not None]
    version_ids = [
        row["submission_version_id"] for row in rows if row["submission_version_id"] is not None
    ]
    processing = processing_states(connection, version_ids)
    projections = projection_states(connection, work_ids, version_ids)
    approval = latest_approval(connection, batch.id)
    # Who and what each name currently resolves to; a closed batch keeps its committed form.
    resolutions = (
        {}
        if batch.state in CLOSED_STATES
        else {item.record_id: item.resolution for item in evaluate(connection, batch).evaluations}
    )
    people_ids = {
        item.target_id
        for items in decisions.values()
        for item in items
        if item.kind == "PERSON" and item.target_id is not None
    } | {item.decided_by for items in decisions.values() for item in items}
    people_ids |= {batch.created_by} | (set() if approval is None else {approval.decided_by})
    for resolution in resolutions.values():
        people_ids |= {
            user_id
            for user_id in (resolution.lead, resolution.supervisor, *resolution.co_researchers)
            if user_id is not None
        }
    for user_id in (batch.committed_by, batch.superseded_by):
        if user_id is not None:
            people_ids.add(user_id)
    records = [
        RecordView(
            id=row["id"],
            ordinal=row["ordinal"],
            source_id=row["source_id"],
            payload=ManifestRecord.model_validate(row["payload"]),
            status=row["status"],
            issues=list(row["issues"]),
            scan_status=row["scan_status"],
            file_sha256=row["file_sha256"],
            file_size=row["file_size"],
            media_type=row["media_type"],
            scanned_at=row["scanned_at"],
            scan_finding=row["scan_finding"],
            reconciliations=decisions[row["id"]],
            research_work_id=row["research_work_id"],
            submission_version_id=row["submission_version_id"],
            resolution=resolutions.get(row["id"]),
            processing=(
                None
                if row["submission_version_id"] is None
                else processing.get(row["submission_version_id"], "QUEUED")
            ),
            search=(
                None
                if row["submission_version_id"] is None
                else projections.search.get(row["submission_version_id"], "WAITING")
            ),
            graph=(
                None
                if row["research_work_id"] is None
                else projections.graph.get(row["research_work_id"], "WAITING")
            ),
        )
        for row in rows
    ]
    return BatchDetail(
        batch=batch,
        records=records,
        approval=approval,
        people=display_names(connection, people_ids),
        areas={area.id: area.name for area in active_research_areas(connection)},
    )


def list_batches(connection: Connection, principal: Principal) -> list[Batch]:
    """Batches the principal administers, or may approve for their department/faculty."""
    if principal.active_role is None:
        return []
    rows = connection.execute(
        select(import_batches).order_by(import_batches.c.created_at.desc(), import_batches.c.id)
    ).mappings()
    found = [_batch(connection, row) for row in rows]
    return [
        batch
        for batch in found
        if is_administrator(principal) or approver_role(principal, batch.department) is not None
    ]


def batch_of_record(connection: Connection, record_id: UUID) -> UUID:
    batch_id = connection.execute(
        select(import_records.c.batch_id).where(import_records.c.id == record_id)
    ).scalar_one_or_none()
    if batch_id is None:
        raise _not_found()
    return batch_id


def require_reconciler(connection: Connection, principal: Principal, batch_id: UUID) -> Batch:
    """A research administrator on a visible batch: they may search accounts and areas."""
    batch = visible_batch(connection, principal, batch_id)
    _require_administrator(principal)
    return batch
