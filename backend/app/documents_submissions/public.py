"""What other parts of ResearchMAP may use from documents and submissions.

- Modules that attach behavior to ResearchOutputs read them here (RM-062).
- The submission orchestrator binds the exact version a submission transition submits,
  and reads the binding back for an idempotent retry (RM-031). Nothing here widens who
  may see a version: that stays in ``versions``.
"""

from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection

from app.documents_submissions.outputs import OutputRuleError, get_output
from app.documents_submissions.versions import (
    Binding,
    SubmissionRuleError,
    bind_version,
    binding_at,
    submission_access,
)
from app.identity.public import Principal


@dataclass(frozen=True, slots=True)
class RepositoryOutputTarget:
    id: UUID
    research_work_id: UUID
    output_type: str
    owner_user_id: UUID
    can_manage_repository: bool


def repository_output_target(
    connection: Connection, principal: Principal, output_id: UUID, *, now: datetime
) -> RepositoryOutputTarget | None:
    """Return an output only when visible; repository mutation belongs to its work owner."""
    try:
        output, access = get_output(connection, principal, output_id, now=now)
    except OutputRuleError as error:
        if error.kind == "not_found":
            return None
        raise
    return RepositoryOutputTarget(
        id=output.id,
        research_work_id=output.research_work_id,
        output_type=output.output_type,
        owner_user_id=access.owner_user_id,
        can_manage_repository=(
            access.audience == "owner" and principal.user_id == access.owner_user_id
        ),
    )


__all__ = [
    "Binding",
    "RepositoryOutputTarget",
    "SubmissionRuleError",
    "bind_version",
    "binding_at",
    "repository_output_target",
    "submission_access",
]
