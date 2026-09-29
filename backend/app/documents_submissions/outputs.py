"""Research outputs (RM-030), as approved on issue #22.

- A research type allows only some output types. ``DISSERTATION`` stays in the global
  list for future institutional variants but no V1 research type enables it.
- A Master's ResearchWork has at most one ``THESIS``.
- The lead researcher and active co-researchers create outputs while acting in their
  researcher role; anyone else who can see the work only reads them.
- Outputs can be added to active and completed work, not archived work.
- Outputs have the work's internal visibility and never become public on their own.

The order of checks: a hidden work is ``not_found``; then an idempotent retry or a
reused key; then ``forbidden`` for anyone but a participant acting as a researcher; then
invalid input; then conflicts with the work's current state.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, RowMapping, select
from sqlalchemy.exc import IntegrityError

from app.documents_submissions.events import research_output_created
from app.documents_submissions.tables import research_outputs
from app.governance_audit.public import record_audit
from app.identity.public import Principal
from app.research_lifecycle.public import WorkAccess, work_access
from app.system.observability import current_correlation_id
from app.system.work import append_outbox_event

OutputType = Literal[
    "THESIS", "DISSERTATION", "ARTICLE", "DATASET", "SOFTWARE", "POSTER", "PRESENTATION"
]
ALLOWED_TYPES: dict[str, tuple[OutputType, ...]] = {
    "BSC_PROJECT": ("ARTICLE", "SOFTWARE", "DATASET", "POSTER", "PRESENTATION"),
    "MASTERS_THESIS": ("THESIS", "ARTICLE", "SOFTWARE", "DATASET", "POSTER", "PRESENTATION"),
    "FACULTY_RESEARCH": ("ARTICLE", "DATASET", "SOFTWARE", "POSTER", "PRESENTATION"),
}
TITLE_MAX = 300
DESCRIPTION_MAX = 2000


class OutputRuleError(Exception):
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


def _not_found() -> OutputRuleError:
    return OutputRuleError("not_found", "not_found", "Resource not found.")


@dataclass(frozen=True, slots=True)
class ResearchOutput:
    id: UUID
    research_work_id: UUID
    output_type: OutputType
    title: str
    description: str | None
    created_by: UUID
    created_at: datetime


def _output(row: RowMapping) -> ResearchOutput:
    return ResearchOutput(
        id=row["id"],
        research_work_id=row["research_work_id"],
        output_type=row["output_type"],
        title=row["title"],
        description=row["description"],
        created_by=row["created_by"],
        created_at=row["created_at"],
    )


def can_create(access: WorkAccess) -> bool:
    return access.as_participant and access.status != "archived"


def visible_work(
    connection: Connection, principal: Principal, research_work_id: UUID, *, now: datetime
) -> WorkAccess:
    access = work_access(connection, principal, research_work_id, now=now)
    if access is None:
        raise _not_found()
    return access


def list_outputs(connection: Connection, research_work_id: UUID) -> list[ResearchOutput]:
    """The work's outputs, newest first; the caller has checked access."""
    rows = connection.execute(
        select(research_outputs)
        .where(research_outputs.c.research_work_id == research_work_id)
        .order_by(research_outputs.c.created_at.desc(), research_outputs.c.id)
    ).mappings()
    return [_output(row) for row in rows]


def get_output(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> tuple[ResearchOutput, WorkAccess]:
    row = (
        connection.execute(select(research_outputs).where(research_outputs.c.id == output_id))
        .mappings()
        .first()
    )
    if row is None:
        raise _not_found()
    output = _output(row)
    return output, visible_work(connection, principal, output.research_work_id, now=now)


def _has_thesis(connection: Connection, research_work_id: UUID) -> bool:
    return (
        connection.execute(
            select(research_outputs.c.id).where(
                research_outputs.c.research_work_id == research_work_id,
                research_outputs.c.output_type == "THESIS",
            )
        ).first()
        is not None
    )


def _thesis_exists() -> OutputRuleError:
    return OutputRuleError(
        "conflict",
        "thesis_exists",
        "This work already has its thesis. Corrections become new versions of the thesis "
        "submission instead.",
    )


def _clean(value: str | None) -> str | None:
    if value is None:
        return None
    text = value.replace("\r\n", "\n").replace("\r", "\n").strip()
    return text or None


def _correlation_id() -> UUID:
    current = current_correlation_id()
    return UUID(current) if current is not None else uuid4()


def create_output(
    connection: Connection,
    principal: Principal,
    research_work_id: UUID,
    *,
    output_type: str,
    title: str,
    description: str | None,
    idempotency_key: str,
    now: datetime,
) -> tuple[ResearchOutput, bool]:
    """Record an output of the work; returns it and whether this call created it."""
    access = visible_work(connection, principal, research_work_id, now=now)
    cleaned_title = _clean(title)
    cleaned_description = _clean(description)

    existing = (
        connection.execute(
            select(research_outputs).where(
                research_outputs.c.created_by == principal.user_id,
                research_outputs.c.idempotency_key == idempotency_key,
            )
        )
        .mappings()
        .first()
    )
    if existing is not None:
        recorded = _output(existing)
        if (
            recorded.research_work_id == research_work_id
            and recorded.output_type == output_type
            and recorded.title == cleaned_title
            and recorded.description == cleaned_description
        ):
            return recorded, False
        raise OutputRuleError(
            "conflict",
            "idempotency_key_reused",
            "This idempotency key was already used for a different request.",
        )

    if not access.as_participant:
        raise OutputRuleError(
            "forbidden",
            "output_not_permitted",
            "Only the researchers of this work can add outputs, acting in their researcher role.",
        )
    problems: list[dict[str, str]] = []
    if output_type not in ALLOWED_TYPES.get(access.research_type, ()):
        problems.append(
            {"field": "output_type", "message": "Choose an output type this research allows."}
        )
    if cleaned_title is None:
        problems.append({"field": "title", "message": "Enter a title."})
    elif len(cleaned_title) > TITLE_MAX:
        problems.append({"field": "title", "message": "Keep the title to 300 characters or fewer."})
    if cleaned_description is not None and len(cleaned_description) > DESCRIPTION_MAX:
        problems.append(
            {
                "field": "description",
                "message": "Keep the description to 2,000 characters or fewer.",
            }
        )
    if problems:
        raise OutputRuleError(
            "invalid",
            "output_invalid",
            "Check the output before adding it.",
            details={"field_errors": problems},
        )
    if access.status == "archived":
        raise OutputRuleError(
            "conflict", "research_work_archived", "Outputs can't be added to archived work."
        )
    assert cleaned_title is not None
    if output_type == "THESIS" and _has_thesis(connection, research_work_id):
        raise _thesis_exists()

    output = ResearchOutput(
        id=uuid4(),
        research_work_id=research_work_id,
        output_type=cast(OutputType, output_type),
        title=cleaned_title,
        description=cleaned_description,
        created_by=principal.user_id,
        created_at=now,
    )
    try:
        with connection.begin_nested():
            connection.execute(
                research_outputs.insert().values(
                    id=output.id,
                    research_work_id=research_work_id,
                    output_type=output_type,
                    title=cleaned_title,
                    description=cleaned_description,
                    created_by=principal.user_id,
                    idempotency_key=idempotency_key,
                    created_at=now,
                )
            )
    except IntegrityError as error:
        # A concurrent request recorded the thesis first; the partial unique index held.
        if output_type == "THESIS":
            raise _thesis_exists() from error
        raise
    record_audit(
        connection,
        action="research_output.created",
        resource_type="research_output",
        resource_id=output.id,
        actor_user_id=principal.user_id,
        actor_role=None if principal.active_role is None else principal.active_role.role_code,
        occurred_at=now,
        details={
            "research_work_id": str(research_work_id),
            "output_type": output_type,
            "department_id": str(access.department_id),
            "faculty_id": str(access.faculty_id),
        },
    )
    append_outbox_event(
        connection,
        research_output_created(
            output_id=output.id,
            research_work_id=research_work_id,
            output_type=output_type,
            department_id=access.department_id,
            owner_user_id=access.owner_user_id,
            actor_user_id=principal.user_id,
            created_at=now,
            correlation_id=_correlation_id(),
        ),
        now=now,
    )
    return output, True
