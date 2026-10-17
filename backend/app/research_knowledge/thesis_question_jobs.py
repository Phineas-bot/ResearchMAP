"""Worker handler that answers queued thesis questions (RM-119)."""

from uuid import UUID

from sqlalchemy import Connection

from app.identity.public import utc_now
from app.integrations.public import AIGateway
from app.intelligence.embeddings import EmbedderProvider, RerankerProvider
from app.research_knowledge.thesis_questions import QUESTION_JOB, run_question
from app.system.work import ClaimedJob, JobHandler


def thesis_question_job_handlers(
    embedders: EmbedderProvider, rerankers: RerankerProvider | None, gateway: AIGateway
) -> dict[str, JobHandler]:
    def answer(connection: Connection, job: ClaimedJob) -> None:
        question_id = UUID(str(job.payload["thesis_question_id"]))
        run_question(connection, embedders, rerankers, gateway, question_id, now=utc_now())

    return {QUESTION_JOB: answer}


__all__ = ["thesis_question_job_handlers"]
