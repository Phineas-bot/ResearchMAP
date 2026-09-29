"""What other modules supply to the research lifecycle (RM-031, issue #23).

A transition that submits a deliverable needs evidence: a clean file, bound to the step in
the same transaction. The lifecycle does not know about files. It asks whoever performs
the submission for a ``SubmissionEvidence`` binder and calls it after recording the step;
if the binder refuses, the step and the binding roll back together.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol
from uuid import UUID

from sqlalchemy import Connection


@dataclass(frozen=True, slots=True)
class SubmissionStep:
    """A submission transition just recorded in the caller's transaction."""

    research_work_id: UUID
    template_id: UUID
    action: str
    from_stage: str
    to_stage: str
    # The workflow revision this step created.
    revision: int
    actor_user_id: UUID
    actor_role: str | None
    occurred_at: datetime


class SubmissionEvidence(Protocol):
    def __call__(self, connection: Connection, step: SubmissionStep, /) -> UUID:
        """Bind the evidence for this step and return its identifier, or raise to refuse."""
        ...


__all__ = ["SubmissionEvidence", "SubmissionStep"]
