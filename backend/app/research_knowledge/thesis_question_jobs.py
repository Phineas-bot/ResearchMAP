"""Worker handler that answers queued thesis questions (RM-119)."""

from uuid import UUID

from sqlalchemy import Connection

from app.identity.public import utc_now
from app.integrations.public import AIGateway
from app.intelligence.embeddings import EmbedderProvider, RerankerProvider
from app.research_knowledge.thesis_questions import QUESTION_JOB, mark_unavailable, run_question
from app.system.work import ClaimedJob, JobHandler


def thesis_question_job_handlers(
    embedders: EmbedderProvider, rerankers: RerankerProvider | None, gateway: AIGateway
) -> dict[str, JobHandler]:
    def answer(connection: Connection, job: ClaimedJob) -> None:
        question_id = UUID(str(job.payload["thesis_question_id"]))
        try:
            with connection.begin_nested():
                run_question(connection, embedders, rerankers, gateway, question_id, now=utc_now())
        except Exception:
            if job.attempts < job.max_attempts:
                raise
            # The last attempt failed: the question shows as unavailable instead of
            # staying queued for ever.
            mark_unavailable(connection, question_id, "failed", now=utc_now())

    return {QUESTION_JOB: answer}


__all__ = ["thesis_question_job_handlers"]
