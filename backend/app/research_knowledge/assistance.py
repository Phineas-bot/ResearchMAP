"""Evidence-linked, advisory AI assistance (RM-081).

A person who may read an exact processed SubmissionVersion asks for a summary, metadata
suggestions, research-area suggestions or a summary of changes since an earlier version
of the same submission. A person who may see two works asks why they are related. The
request is stored QUEUED; the worker calls the AI Gateway and completes the report once.

Rules this module keeps:

- A report is never more visible than its source. ``VERSION`` reports are shown to whoever
  may currently read the exact version; related-work explanations only to their requester,
  and only while both works stay visible to them.
- The model sees passages by reference only. The server maps every citation back to the
  stored chunk, so evidence offsets and excerpts are ResearchMAP's, never the model's. A
  statement without document evidence is kept and marked ``UNSUPPORTED``.
- Nothing here writes authoritative state. Metadata becomes institutional only through a
  person's RM-033 decision, and suggested research areas are never recorded on the work.
- A disabled or failing provider produces a typed state, never an empty result, and no
  manual workflow depends on it.
"""

import hashlib
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from difflib import SequenceMatcher
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from pydantic import BaseModel
from sqlalchemy import Connection, RowMapping, and_, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.documents_submissions.public import (
    compliance_source,
    processed_versions,
    submission_version_access,
    version_numbers,
)
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.integrations.public import (
    AIGateway,
    AIInput,
    AIRequest,
    AISucceeded,
    AITask,
    CallProvenance,
    ClassifyResearchAreaOutput,
    ExplainRelatedWorkOutput,
    ExtractSemanticMetadataOutput,
    SummarizeDocumentOutput,
    SummarizeVersionChangesOutput,
    prompt_template_digest,
)
from app.research_knowledge.tables import (
    ai_assistance_reports,
    document_chunks,
    research_areas,
    research_search_documents,
    research_search_states,
)
from app.research_lifecycle.public import visible_work_search_query, work_access, work_scope
from app.system.observability import current_correlation_id
from app.system.work import enqueue_job

AssistanceTask = Literal["SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES", "RELATED_WORK"]
VersionTask = Literal["SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES"]
AssistanceState = Literal["disabled", "available", "unavailable"]

ASSISTANCE_JOB = "research_knowledge.ai_assistance"
GATEWAY_TASKS: Mapping[str, AITask] = {
    "SUMMARY": "summarize_document",
    "METADATA": "extract_semantic_metadata",
    "RESEARCH_AREAS": "classify_research_area",
    "VERSION_CHANGES": "summarize_version_changes",
    "RELATED_WORK": "explain_related_work",
}
PURPOSES: Mapping[str, str] = {
    "SUMMARY": "advisory summary of a submission version for the person who asked",
    "METADATA": "advisory metadata suggestions for RM-033 human validation",
    "RESEARCH_AREAS": "advisory research-area suggestions for human review",
    "VERSION_CHANGES": "advisory summary of changes between two versions of one submission",
    "RELATED_WORK": "advisory explanation of how two visible research works relate",
}
# The gateway accepts at most 50 inputs; the taxonomy takes one.
MAX_PASSAGES = 40
MAX_PAIR_PASSAGES = 20
MAX_TAXONOMY_CHARACTERS = 20_000
EXCERPT_CHARACTERS = 300

ADVISORY = (
    "AI assistance is advisory: it informs a person's judgement and does not decide anything."
)
MODEL_LIMITATION = (
    "It comes from a language model and can be wrong or incomplete. "
    "Check each statement against its cited passage."
)
UNSUPPORTED_LIMITATION = "Statements marked Unsupported have no matching passage in the document."
TASK_LIMITATIONS: Mapping[str, str] = {
    "METADATA": (
        "Suggested metadata becomes institutional metadata only when a person accepts or "
        "corrects it."
    ),
    "RESEARCH_AREAS": "Suggested research areas are not recorded against the work.",
    "VERSION_CHANGES": "Only passages whose text differs between the two versions were read.",
    "RELATED_WORK": (
        "This explanation is visible only to you and compares the latest indexed version "
        "of each work."
    ),
}
UNAVAILABLE_LIMITATION = "No assistance was produced. You can continue without it."
NO_CHANGES_LIMITATION = "The processed text of both versions is identical, so no model was used."


class AssistanceRuleError(Exception):
    def __init__(
        self, kind: Literal["not_found", "conflict", "invalid"], code: str, message: str
    ) -> None:
        super().__init__(message)
        self.kind = kind
        self.code = code
        self.message = message


def _not_found() -> AssistanceRuleError:
    return AssistanceRuleError("not_found", "not_found", "Resource not found.")


def _invalid(message: str) -> AssistanceRuleError:
    return AssistanceRuleError("invalid", "ai_assistance_invalid", message)


def _not_ready() -> AssistanceRuleError:
    return AssistanceRuleError(
        "conflict",
        "ai_assistance_source_not_ready",
        "This version has no completed text extraction to assist with yet.",
    )


# Outcomes that say whether the provider answered. Invalid output means it did answer.
_PROVIDER_FAILURES = ("timeout", "provider_unavailable", "circuit_open")
_PROVIDER_OUTCOMES = (*_PROVIDER_FAILURES, "invalid_output")


def assistance_state(
    connection: Connection, gateway: AIGateway, *, now: datetime
) -> AssistanceState:
    """Whether assistance is off, or how the provider last behaved for the worker.

    Jobs run in the worker process, whose gateway circuit this process cannot see, so the
    state comes from outcomes the worker recorded in PostgreSQL: the newest outcome that
    involved the provider, if it was an outage within the circuit-reset period.
    """
    if gateway.health().state == "disabled":
        return "disabled"
    reset = timedelta(seconds=gateway.configuration.circuit_reset_seconds)
    latest = (
        connection.execute(
            select(ai_assistance_reports.c.unavailable_reason, ai_assistance_reports.c.completed_at)
            .where(
                ai_assistance_reports.c.completed_at.is_not(None),
                (ai_assistance_reports.c.status == "COMPLETE")
                | ai_assistance_reports.c.unavailable_reason.in_(_PROVIDER_OUTCOMES),
            )
            .order_by(ai_assistance_reports.c.completed_at.desc())
            .limit(1)
        )
        .mappings()
        .first()
    )
    if (
        latest is not None
        and latest["unavailable_reason"] in _PROVIDER_FAILURES
        and latest["completed_at"] >= now - reset
    ):
        return "unavailable"
    return "available"


def _require_enabled(gateway: AIGateway) -> None:
    if gateway.health().state == "disabled":
        raise AssistanceRuleError(
            "conflict",
            "ai_assistance_disabled",
            "AI assistance is turned off. You can continue without it.",
        )


def _digest(value: object) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _correlation_id() -> UUID:
    value = current_correlation_id()
    return UUID(value) if value is not None else uuid4()


def _actor(principal: Principal) -> str:
    return principal.active_role.role_code if principal.active_role is not None else "authenticated"


# Reports


@dataclass(frozen=True, slots=True)
class AssistanceReport:
    id: UUID
    task: str
    status: str
    unavailable_reason: str | None
    version_number: int
    compared_version_number: int | None
    related_work_id: UUID | None
    related_work_title: str | None
    requested_by: UUID
    requested_at: datetime
    completed_at: datetime | None
    claims: list[dict[str, Any]]
    provenance: dict[str, Any] | None
    passages_used: int | None
    passages_total: int | None
    stale_reasons: tuple[str, ...]
    limitations: list[str]


def _row(connection: Connection, report_id: UUID, *, lock: bool = False) -> RowMapping | None:
    statement = select(ai_assistance_reports).where(ai_assistance_reports.c.id == report_id)
    if lock:
        statement = statement.with_for_update()
    return connection.execute(statement).mappings().first()


def _taxonomy(connection: Connection) -> tuple[list[tuple[UUID, str]], str]:
    rows = connection.execute(
        select(research_areas.c.id, research_areas.c.name)
        .where(research_areas.c.active.is_(True))
        .order_by(research_areas.c.name, research_areas.c.id)
    )
    areas = [(row.id, row.name) for row in rows]
    return areas, _digest([[str(area_id), name] for area_id, name in areas])


def _latest_search_document(connection: Connection, work_id: UUID) -> RowMapping | None:
    """The work's newest READY RM-050 search document: the text RM-050 already lets its
    viewers search."""
    return (
        connection.execute(
            select(
                research_search_documents.c.submission_version_id,
                research_search_documents.c.submission_id,
                research_search_documents.c.processing_run_id,
                research_search_documents.c.source_digest,
            )
            .join(
                research_search_states,
                research_search_states.c.submission_version_id
                == research_search_documents.c.submission_version_id,
            )
            .where(
                research_search_documents.c.research_work_id == work_id,
                research_search_states.c.status == "READY",
                research_search_states.c.source_digest == research_search_documents.c.source_digest,
            )
            .order_by(
                research_search_documents.c.submitted_at.desc(),
                research_search_documents.c.submission_version_id.desc(),
            )
            .limit(1)
        )
        .mappings()
        .first()
    )


def _source_identity(row: RowMapping) -> dict[str, str]:
    return {
        "submission_version_id": str(row["submission_version_id"]),
        "processing_run_id": str(row["processing_run_id"]),
        "source_digest": str(row["source_digest"]),
    }


def _visible_work_ids(connection: Connection, principal: Principal) -> set[UUID]:
    query = visible_work_search_query(principal).subquery()
    return set(connection.execute(select(query.c.research_work_id)).scalars())


def _stale_reasons(
    connection: Connection, gateway: AIGateway, row: RowMapping, newer_exists: bool
) -> tuple[str, ...]:
    if row["status"] not in {"COMPLETE", "NO_CHANGES"}:
        return ()
    reasons: list[str] = []
    if newer_exists:
        reasons.append("NEWER_VERSION")
    if row["task"] == "RELATED_WORK":
        digests = cast(dict[str, Any], row["source_digests"] or {})
        for side, work_id in (
            ("work", row["research_work_id"]),
            ("related", row["related_work_id"]),
        ):
            current = _latest_search_document(connection, work_id)
            if current is None or _source_identity(current) != digests.get(side):
                reasons.append("SOURCE_CHANGED")
                break
    provenance = cast(dict[str, Any] | None, row["provenance"])
    health = gateway.health()
    if (
        provenance is not None
        and health.provider is not None
        and (
            provenance.get("provider") != health.provider
            or provenance.get("configured_model_revision") != health.model_revision
        )
    ):
        reasons.append("MODEL_CHANGED")
    if provenance is not None and provenance.get("prompt_template_sha256") != (
        prompt_template_digest(GATEWAY_TASKS[row["task"]])
    ):
        reasons.append("PROMPT_CHANGED")
    if row["task"] == "RESEARCH_AREAS" and row["taxonomy_digest"] != _taxonomy(connection)[1]:
        reasons.append("TAXONOMY_CHANGED")
    return tuple(reasons)


def _reports(
    connection: Connection, gateway: AIGateway, rows: Sequence[RowMapping]
) -> list[AssistanceReport]:
    version_ids = {
        version_id
        for row in rows
        for version_id in (row["submission_version_id"], row["compared_version_id"])
        if version_id is not None
    }
    numbers = version_numbers(connection, list(version_ids))
    latest: dict[UUID, int] = {}
    for submission_id in {row["submission_id"] for row in rows if row["task"] != "RELATED_WORK"}:
        processed = processed_versions(connection, submission_id)
        latest[submission_id] = max((item.version_number for item in processed), default=0)
    reports: list[AssistanceReport] = []
    for row in rows:
        number = numbers.get(row["submission_version_id"], 0)
        newer = row["task"] != "RELATED_WORK" and latest.get(row["submission_id"], 0) > number
        related = (
            None
            if row["related_work_id"] is None
            else work_scope(connection, row["related_work_id"])
        )
        provenance = cast(dict[str, Any] | None, row["provenance"])
        reports.append(
            AssistanceReport(
                id=row["id"],
                task=row["task"],
                status=row["status"],
                unavailable_reason=row["unavailable_reason"],
                version_number=number,
                compared_version_number=(
                    None
                    if row["compared_version_id"] is None
                    else numbers.get(row["compared_version_id"])
                ),
                related_work_id=row["related_work_id"],
                related_work_title=None if related is None else related.title,
                requested_by=row["requested_by"],
                requested_at=row["requested_at"],
                completed_at=row["completed_at"],
                claims=list(row["claims"]),
                provenance=provenance,
                passages_used=row["passages_used"],
                passages_total=row["passages_total"],
                stale_reasons=_stale_reasons(connection, gateway, row, newer),
                limitations=list(row["limitations"]),
            )
        )
    return reports


def version_reports(
    connection: Connection,
    principal: Principal,
    gateway: AIGateway,
    version_id: UUID,
    *,
    now: datetime,
) -> list[AssistanceReport]:
    """Assistance on this exact version, for anyone who may read it now.

    A summary of changes quotes both versions, so it is shown only to people who may
    currently read the compared version as well.
    """
    if submission_version_access(connection, principal, version_id, now=now) is None:
        raise _not_found()
    rows = connection.execute(
        select(ai_assistance_reports)
        .where(
            ai_assistance_reports.c.submission_version_id == version_id,
            ai_assistance_reports.c.visibility == "VERSION",
        )
        .order_by(ai_assistance_reports.c.requested_at.desc(), ai_assistance_reports.c.id)
    ).mappings()
    readable: dict[UUID, bool] = {}

    def may_read(compared_id: UUID) -> bool:
        if compared_id not in readable:
            readable[compared_id] = (
                submission_version_access(connection, principal, compared_id, now=now) is not None
            )
        return readable[compared_id]

    visible = [
        row
        for row in rows
        if row["compared_version_id"] is None or may_read(row["compared_version_id"])
    ]
    return _reports(connection, gateway, visible)


def related_work_reports(
    connection: Connection,
    principal: Principal,
    gateway: AIGateway,
    work_id: UUID,
    *,
    now: datetime,
) -> list[AssistanceReport]:
    """The requester's own explanations, while both works remain visible to them."""
    if work_access(connection, principal, work_id, now=now) is None:
        raise _not_found()
    visible = _visible_work_ids(connection, principal)
    rows = [
        row
        for row in connection.execute(
            select(ai_assistance_reports)
            .where(
                ai_assistance_reports.c.research_work_id == work_id,
                ai_assistance_reports.c.task == "RELATED_WORK",
                ai_assistance_reports.c.requested_by == principal.user_id,
            )
            .order_by(ai_assistance_reports.c.requested_at.desc(), ai_assistance_reports.c.id)
        ).mappings()
        if row["related_work_id"] in visible
    ]
    return _reports(connection, gateway, rows)


def _keyed(connection: Connection, principal: Principal, key: str) -> RowMapping | None:
    return (
        connection.execute(
            select(ai_assistance_reports).where(
                ai_assistance_reports.c.requested_by == principal.user_id,
                ai_assistance_reports.c.idempotency_key == key,
            )
        )
        .mappings()
        .first()
    )


def _reused(row: RowMapping, **expected: object) -> bool:
    if any(row[name] != value for name, value in expected.items()):
        raise AssistanceRuleError(
            "conflict",
            "idempotency_key_reused",
            "This idempotency key was already used for another request.",
        )
    return True


def _queued(connection: Connection, principal: Principal, **identity: object) -> UUID | None:
    conditions = [
        ai_assistance_reports.c.requested_by == principal.user_id,
        ai_assistance_reports.c.status == "QUEUED",
    ]
    for name, value in identity.items():
        column = ai_assistance_reports.c[name]
        conditions.append(column.is_(None) if value is None else column == value)
    return connection.execute(
        select(ai_assistance_reports.c.id).where(and_(*conditions)).limit(1)
    ).scalar_one_or_none()


def _insert(
    connection: Connection,
    principal: Principal,
    *,
    key: str,
    now: datetime,
    values: dict[str, Any],
    expected: Mapping[str, object],
) -> tuple[UUID, bool]:
    """Insert once per requester and key. A concurrent request with the same key waits on
    the unique index, then returns the winner's report (or a key-reuse conflict)."""
    inserted = connection.execute(
        postgres_insert(ai_assistance_reports)
        .values(
            id=uuid4(),
            status="QUEUED",
            requested_by=principal.user_id,
            idempotency_key=key,
            requested_at=now,
            claims=[],
            limitations=[],
            **values,
        )
        .on_conflict_do_nothing(
            index_elements=[
                ai_assistance_reports.c.requested_by,
                ai_assistance_reports.c.idempotency_key,
            ]
        )
        .returning(ai_assistance_reports.c.id)
    ).scalar_one_or_none()
    if inserted is None:
        winner = _keyed(connection, principal, key)
        assert winner is not None
        _reused(winner, **expected)
        return winner["id"], False
    report_id: UUID = inserted
    enqueue_job(
        connection,
        kind=ASSISTANCE_JOB,
        payload={"ai_assistance_report_id": str(report_id)},
        idempotency_key=f"ai-assistance:{report_id}",
        correlation_id=_correlation_id(),
        now=now,
        max_attempts=3,
    )
    record_audit(
        connection,
        action="ai_assistance.requested",
        resource_type="ai_assistance_report",
        resource_id=report_id,
        actor_user_id=principal.user_id,
        actor_role=_actor(principal),
        occurred_at=now,
        details={
            "task": values["task"],
            "submission_version_id": str(values["submission_version_id"]),
            "compared_version_id": (
                None
                if values.get("compared_version_id") is None
                else str(values["compared_version_id"])
            ),
            "related_work_id": (
                None if values.get("related_work_id") is None else str(values["related_work_id"])
            ),
        },
    )
    return report_id, True


def request_version_assistance(
    connection: Connection,
    principal: Principal,
    gateway: AIGateway,
    version_id: UUID,
    *,
    task: str,
    compared_version_id: UUID | None,
    idempotency_key: str,
    now: datetime,
) -> tuple[UUID, bool]:
    """Queue assistance on an exact version; returns the report id and whether it is new."""
    access = submission_version_access(connection, principal, version_id, now=now)
    if access is None:
        raise _not_found()
    if task not in {"SUMMARY", "METADATA", "RESEARCH_AREAS", "VERSION_CHANGES"}:
        raise _invalid("Choose a supported assistance task.")
    keyed = _keyed(connection, principal, idempotency_key)
    if keyed is not None and _reused(
        keyed,
        task=task,
        submission_version_id=version_id,
        compared_version_id=compared_version_id,
    ):
        return keyed["id"], False
    _require_enabled(gateway)
    source = compliance_source(connection, version_id)
    if source is None:
        raise _not_ready()
    compared_run_id: UUID | None = None
    if task == "VERSION_CHANGES":
        if compared_version_id is None:
            raise _invalid("Choose the earlier version to compare with.")
        if submission_version_access(connection, principal, compared_version_id, now=now) is None:
            raise _not_found()
        compared = compliance_source(connection, compared_version_id)
        if compared is None or compared.submission_id != source.submission_id:
            raise _invalid("Compare with an earlier processed version of the same submission.")
        numbers = version_numbers(connection, [version_id, compared_version_id])
        if numbers[compared_version_id] >= numbers[version_id]:
            raise _invalid("Compare with an earlier processed version of the same submission.")
        compared_run_id = compared.processing_run_id
    elif compared_version_id is not None:
        raise _invalid("Only a version-changes request compares two versions.")
    existing = _queued(
        connection,
        principal,
        task=task,
        submission_version_id=version_id,
        compared_version_id=compared_version_id,
        visibility="VERSION",
    )
    if existing is not None:
        return existing, False
    return _insert(
        connection,
        principal,
        key=idempotency_key,
        now=now,
        values={
            "task": task,
            "research_work_id": source.research_work_id,
            "submission_version_id": version_id,
            "submission_id": source.submission_id,
            "processing_run_id": source.processing_run_id,
            "compared_version_id": compared_version_id,
            "compared_processing_run_id": compared_run_id,
            "visibility": "VERSION",
        },
        expected={
            "task": task,
            "submission_version_id": version_id,
            "compared_version_id": compared_version_id,
        },
    )


def request_related_work(
    connection: Connection,
    principal: Principal,
    gateway: AIGateway,
    work_id: UUID,
    *,
    related_work_id: UUID,
    idempotency_key: str,
    now: datetime,
) -> tuple[UUID, bool]:
    """Queue a private explanation of how two visible works relate."""
    if work_access(connection, principal, work_id, now=now) is None:
        raise _not_found()
    visible = _visible_work_ids(connection, principal)
    if work_id not in visible or related_work_id not in visible:
        raise _not_found()
    if related_work_id == work_id:
        raise _invalid("Choose a different research work to compare with.")
    keyed = _keyed(connection, principal, idempotency_key)
    if keyed is not None and _reused(
        keyed, task="RELATED_WORK", research_work_id=work_id, related_work_id=related_work_id
    ):
        return keyed["id"], False
    _require_enabled(gateway)
    source = _latest_search_document(connection, work_id)
    related = _latest_search_document(connection, related_work_id)
    if source is None or related is None:
        raise AssistanceRuleError(
            "conflict",
            "ai_assistance_source_not_ready",
            "Both works need a searchable submitted version before they can be explained.",
        )
    existing = _queued(
        connection,
        principal,
        task="RELATED_WORK",
        research_work_id=work_id,
        related_work_id=related_work_id,
    )
    if existing is not None:
        return existing, False
    return _insert(
        connection,
        principal,
        key=idempotency_key,
        now=now,
        values={
            "task": "RELATED_WORK",
            "research_work_id": work_id,
            "submission_version_id": source["submission_version_id"],
            "submission_id": source["submission_id"],
            "processing_run_id": source["processing_run_id"],
            "related_work_id": related_work_id,
            "related_version_id": related["submission_version_id"],
            "source_digests": {
                "work": _source_identity(source),
                "related": _source_identity(related),
            },
            "visibility": "REQUESTER",
        },
        expected={
            "task": "RELATED_WORK",
            "research_work_id": work_id,
            "related_work_id": related_work_id,
        },
    )


# The worker


@dataclass(frozen=True, slots=True)
class Passage:
    reference: str
    version_number: int
    text: str
    text_sha256: str
    page_number: int | None
    start_offset: int
    end_offset: int


def _passages(
    connection: Connection, run_id: UUID, version_number: int, prefix: str
) -> list[Passage]:
    rows = connection.execute(
        select(document_chunks)
        .where(document_chunks.c.processing_run_id == run_id)
        .order_by(document_chunks.c.ordinal)
    ).mappings()
    return [
        Passage(
            reference=f"{prefix}:{index}",
            version_number=version_number,
            text=row["text"],
            text_sha256=row["text_sha256"],
            page_number=row["page_number"],
            start_offset=row["start_offset"],
            end_offset=row["end_offset"],
        )
        for index, row in enumerate(rows)
    ]


def _changed_passages(
    later: Sequence[Passage], earlier: Sequence[Passage]
) -> tuple[list[Passage], list[Passage]]:
    """Passages outside the longest in-order runs both versions share.

    A sequence diff keeps order and multiplicity, so moved sections and a removed
    duplicate are reported. When the text differs only outside the passages, every
    passage of both versions is returned so the change still reaches the model.
    """
    matcher = SequenceMatcher(
        a=[item.text_sha256 for item in earlier],
        b=[item.text_sha256 for item in later],
        autojunk=False,
    )
    changed_earlier: list[Passage] = []
    changed_later: list[Passage] = []
    for tag, earlier_start, earlier_end, later_start, later_end in matcher.get_opcodes():
        if tag != "equal":
            changed_earlier.extend(earlier[earlier_start:earlier_end])
            changed_later.extend(later[later_start:later_end])
    if not changed_earlier and not changed_later:
        return list(later), list(earlier)
    return changed_later, changed_earlier


def _evidence(passage: Passage, start: int | None = None, end: int | None = None) -> dict[str, Any]:
    """A span in RM-032's convention: offsets within the page (or document) text."""
    begin = 0 if start is None else start
    finish = len(passage.text) if end is None else end
    return {
        "reference": passage.reference,
        "version_number": passage.version_number,
        "page_number": passage.page_number,
        "start_offset": passage.start_offset + begin,
        "end_offset": passage.start_offset + finish,
        "excerpt": passage.text[begin:finish][:EXCERPT_CHARACTERS],
    }


def _find(value: str, passage: Passage) -> tuple[int, int] | None:
    """Where the value appears in the passage, ignoring case and differences in spacing."""
    words = value.split()
    if not words:
        return None
    match = re.search(r"\s+".join(re.escape(word) for word in words), passage.text, re.IGNORECASE)
    return None if match is None else (match.start(), match.end())


def _claim(kind: str, **fields: Any) -> dict[str, Any]:
    claim: dict[str, Any] = {
        "kind": kind,
        "text": None,
        "field": None,
        "keywords": None,
        "research_area": None,
        "confidence": None,
        "support": "UNSUPPORTED",
        "unsupported_reason": None,
        "evidence": [],
    }
    claim.update(fields)
    return claim


def _cited(references: Sequence[str], passages: Mapping[str, Passage]) -> list[Passage]:
    return [passages[reference] for reference in references if reference in passages]


def _statement(kind: str, text: str, references: Sequence[str], passages: Mapping[str, Passage]):
    cited = _cited(references, passages)
    if not cited:
        return _claim(kind, text=text, unsupported_reason="NO_DOCUMENT_EVIDENCE")
    return _claim(
        kind, text=text, support="SUPPORTED", evidence=[_evidence(item) for item in cited]
    )


def _keywords(value: str) -> list[str]:
    found: dict[str, str] = {}
    for item in re.split(r"[;,]", value):
        cleaned = " ".join(item.split())
        if cleaned:
            found.setdefault(cleaned.casefold(), cleaned)
    return list(found.values())


def _metadata_claims(
    output: ExtractSemanticMetadataOutput, passages: Mapping[str, Passage]
) -> list[dict[str, Any]]:
    claims: list[dict[str, Any]] = []
    for candidate in output.candidates:
        field = candidate.field.upper()
        if candidate.outcome == "not_found" or candidate.value is None:
            claims.append(
                _claim(
                    "METADATA",
                    field=field,
                    confidence=candidate.confidence,
                    unsupported_reason="NOT_FOUND_IN_DOCUMENT",
                )
            )
            continue
        value = candidate.value
        keywords = _keywords(value) if field == "KEYWORDS" else None
        cited = _cited(candidate.source_references, passages)
        base = {
            "field": field,
            "text": value,
            "keywords": keywords,
            "confidence": candidate.confidence,
        }
        if not cited:
            claims.append(_claim("METADATA", **base, unsupported_reason="NO_DOCUMENT_EVIDENCE"))
            continue
        # Every part of the value must appear in a passage it cites.
        parts = keywords if keywords else [value]
        evidence: list[dict[str, Any]] = []
        for part in parts:
            span = next(
                (
                    (passage, found)
                    for passage in cited
                    if (found := _find(part, passage)) is not None
                ),
                None,
            )
            if span is None:
                evidence = []
                break
            passage, (start, end) = span
            evidence.append(_evidence(passage, start, end))
        if not evidence:
            claims.append(
                _claim("METADATA", **base, unsupported_reason="VALUE_NOT_IN_CITED_PASSAGE")
            )
        else:
            claims.append(_claim("METADATA", **base, support="SUPPORTED", evidence=evidence))
    return claims


def _area_claims(
    output: ClassifyResearchAreaOutput,
    passages: Mapping[str, Passage],
    areas: Sequence[tuple[UUID, str]],
) -> list[dict[str, Any]]:
    by_name = {name.casefold(): (area_id, name) for area_id, name in areas}
    claims: list[dict[str, Any]] = []
    for candidate in output.candidates:
        matched = by_name.get(" ".join(candidate.label.split()).casefold())
        claim = _statement("RESEARCH_AREA", candidate.label, candidate.source_references, passages)
        claim["confidence"] = candidate.confidence
        claim["research_area"] = (
            None if matched is None else {"id": str(matched[0]), "name": matched[1]}
        )
        claims.append(claim)
    return claims


def _claims(
    task: str,
    output: BaseModel,
    passages: Mapping[str, Passage],
    areas: Sequence[tuple[UUID, str]],
) -> list[dict[str, Any]]:
    if isinstance(output, ExtractSemanticMetadataOutput):
        return _metadata_claims(output, passages)
    if isinstance(output, ClassifyResearchAreaOutput):
        return _area_claims(output, passages, areas)
    if isinstance(output, ExplainRelatedWorkOutput):
        return [_statement("EXPLANATION", output.explanation, output.source_references, passages)]
    if isinstance(output, SummarizeVersionChangesOutput):
        return [_statement("VERSION_CHANGES", output.summary, output.source_references, passages)]
    summary = cast(SummarizeDocumentOutput, output)
    return [_statement(task, summary.summary, summary.source_references, passages)]


def _provenance(call: CallProvenance, output_sha256: str | None, configured: str | None):
    """Stored provenance. Responses expose a subset; digests remain for staleness."""
    return {
        "provider": call.provider,
        "provider_locality": call.provider_locality,
        "adapter_version": call.adapter_version,
        "model": call.model,
        "model_revision": call.model_revision,
        "configured_model_revision": configured,
        "prompt_template_id": call.prompt_template_id,
        "prompt_template_version": call.prompt_template_version,
        "prompt_template_sha256": call.prompt_template_sha256,
        "configuration_sha256": call.configuration_sha256,
        "policy_version": call.policy_version,
        "egress": call.egress,
        "input_references": [item.reference for item in call.inputs],
        "input_sha256": {item.reference: item.sent_sha256 for item in call.inputs},
        "output_schema": call.output_schema,
        "output_schema_version": call.output_schema_version,
        "output_sha256": output_sha256,
        "attempts": call.attempts,
        "requested_at": call.requested_at.isoformat(),
        "completed_at": call.completed_at.isoformat(),
    }


def _complete(
    connection: Connection,
    report_id: UUID,
    *,
    status: str,
    now: datetime,
    reason: str | None = None,
    claims: list[dict[str, Any]] | None = None,
    provenance: dict[str, Any] | None = None,
    limitations: list[str],
    used: int | None = None,
    total: int | None = None,
    taxonomy_digest: str | None = None,
) -> None:
    connection.execute(
        update(ai_assistance_reports)
        .where(
            ai_assistance_reports.c.id == report_id,
            ai_assistance_reports.c.status == "QUEUED",
        )
        .values(
            status=status,
            unavailable_reason=reason,
            claims=claims or [],
            provenance=provenance,
            limitations=limitations,
            passages_used=used,
            passages_total=total,
            taxonomy_digest=taxonomy_digest,
            completed_at=now,
        )
    )


def _number(connection: Connection, version_id: UUID) -> int:
    return version_numbers(connection, [version_id]).get(version_id, 0)


def run_assistance(
    connection: Connection, gateway: AIGateway, report_id: UUID, *, now: datetime
) -> None:
    """Complete one queued report exactly once. Never raises for provider failure."""
    row = _row(connection, report_id, lock=True)
    if row is None or row["status"] != "QUEUED":
        return
    task = str(row["task"])
    unavailable = [UNAVAILABLE_LIMITATION]

    def source_lost() -> None:
        _complete(
            connection,
            report_id,
            status="UNAVAILABLE",
            reason="source_unavailable",
            now=now,
            limitations=unavailable,
        )

    taxonomy: list[tuple[UUID, str]] = []
    taxonomy_digest: str | None = None
    extra: list[AIInput] = []
    if task == "RELATED_WORK":
        digests = cast(dict[str, Any], row["source_digests"])
        current = _latest_search_document(connection, row["research_work_id"])
        related = _latest_search_document(connection, row["related_work_id"])
        if (
            current is None
            or related is None
            or _source_identity(current) != digests["work"]
            or _source_identity(related) != digests["related"]
        ):
            source_lost()
            return
        work_passages = _passages(
            connection,
            current["processing_run_id"],
            _number(connection, current["submission_version_id"]),
            "work",
        )
        related_passages = _passages(
            connection,
            related["processing_run_id"],
            _number(connection, related["submission_version_id"]),
            "related",
        )
        candidates = [*work_passages, *related_passages]
        sent = [*work_passages[:MAX_PAIR_PASSAGES], *related_passages[:MAX_PAIR_PASSAGES]]
    else:
        source = compliance_source(connection, row["submission_version_id"])
        if source is None or source.processing_run_id != row["processing_run_id"]:
            source_lost()
            return
        later = _passages(
            connection,
            source.processing_run_id,
            _number(connection, row["submission_version_id"]),
            "passage",
        )
        if task == "VERSION_CHANGES":
            compared = compliance_source(connection, row["compared_version_id"])
            if compared is None or compared.processing_run_id != row["compared_processing_run_id"]:
                source_lost()
                return
            earlier = _passages(
                connection,
                compared.processing_run_id,
                _number(connection, row["compared_version_id"]),
                "earlier",
            )
            # Identical text is the only "no changes": a reordering or a removed duplicate
            # passage is a real change, even when every passage also appears in the other.
            if source.text_sha256 == compared.text_sha256:
                _complete(
                    connection,
                    report_id,
                    status="NO_CHANGES",
                    now=now,
                    limitations=[ADVISORY, NO_CHANGES_LIMITATION],
                    used=0,
                    total=0,
                )
                return
            changed_later, changed_earlier = _changed_passages(later, earlier)
            candidates = [*changed_later, *changed_earlier]
            sent = [*changed_later[:MAX_PAIR_PASSAGES], *changed_earlier[:MAX_PAIR_PASSAGES]]
        else:
            candidates = later
            sent = later[:MAX_PASSAGES]
        if task == "RESEARCH_AREAS":
            taxonomy, taxonomy_digest = _taxonomy(connection)
            names = "\n".join(name for _, name in taxonomy) or "No research areas are defined."
            extra.append(
                AIInput(
                    reference="taxonomy:research_areas",
                    data_class="internal_metadata",
                    text=names[:MAX_TAXONOMY_CHARACTERS],
                )
            )
    if not sent:
        source_lost()
        return
    request = AIRequest(
        task=GATEWAY_TASKS[task],
        purpose=PURPOSES[task],
        inputs=(
            *(
                AIInput(reference=item.reference, data_class="research_content", text=item.text)
                for item in sent
            ),
            *extra,
        ),
    )
    configured = gateway.health().model_revision
    result = gateway.run(request)
    if not isinstance(result, AISucceeded):
        _complete(
            connection,
            report_id,
            status="UNAVAILABLE",
            reason=result.reason,
            now=now,
            provenance=(
                None
                if result.provenance is None
                else _provenance(result.provenance, None, configured)
            ),
            limitations=unavailable,
            used=len(sent),
            total=len(candidates),
            taxonomy_digest=taxonomy_digest,
        )
        return
    passages = {item.reference: item for item in sent}
    claims = _claims(task, result.output, passages, taxonomy)
    limitations = [ADVISORY, MODEL_LIMITATION]
    if task in TASK_LIMITATIONS:
        limitations.append(TASK_LIMITATIONS[task])
    if any(claim["support"] == "UNSUPPORTED" for claim in claims):
        limitations.append(UNSUPPORTED_LIMITATION)
    if len(sent) < len(candidates):
        limitations.append(f"Only {len(sent)} of {len(candidates)} passages were read.")
    _complete(
        connection,
        report_id,
        status="COMPLETE",
        now=now,
        claims=claims,
        provenance=_provenance(result.provenance, result.provenance.output_sha256, configured),
        limitations=limitations,
        used=len(sent),
        total=len(candidates),
        taxonomy_digest=taxonomy_digest,
    )
