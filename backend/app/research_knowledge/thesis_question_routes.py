"""Examiners' questions about the thesis version a review case examines (RM-119)."""

from collections.abc import Generator
from contextlib import contextmanager
from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.research_knowledge.thesis_questions import (
    MAX_QUESTION,
    MIN_QUESTION,
    AskedQuestion,
    ThesisQuestionError,
    ask,
    asked_questions,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
Reader = Annotated[Principal, Depends(require_principal)]


@contextmanager
def rules() -> Generator[None]:
    try:
        yield
    except ThesisQuestionError as error:
        raise ApplicationProblem(
            error.status_code, error.code, error.message, error.details
        ) from error


class QuestionRequest(BaseModel):
    question: Annotated[str, Field(min_length=MIN_QUESTION, max_length=MAX_QUESTION)]


class StatementView(BaseModel):
    statement: str
    # The numbers of the passages that support it; empty means unsupported.
    passages: list[int]


class PassageView(BaseModel):
    n: int
    # The page in the PDF, when the text came from a PDF page.
    page_number: int | None
    excerpt: str


class QuestionView(BaseModel):
    id: UUID
    question: str
    # queued: the worker hasn't answered yet; answered; not_found: the version doesn't
    # seem to say; declined: the question asks for a judgement; unavailable: AI is off or
    # failed, or the version has no extracted text.
    status: Literal["queued", "answered", "not_found", "declined", "unavailable"]
    asked_at: datetime
    completed_at: datetime | None
    version_number: int
    submission_version_id: UUID
    # Asked about an earlier version than the one this case examines.
    out_of_date: bool
    statements: list[StatementView]
    passages: list[PassageView]
    model: str | None


class QuestionsView(BaseModel):
    """The asker's own questions about this submission, newest first. Private to them."""

    version_number: int
    items: list[QuestionView]


def _view(item: AskedQuestion, current_version_id: UUID) -> QuestionView:
    return QuestionView(
        id=item.id,
        question=item.question,
        status=item.status,
        asked_at=item.asked_at,
        completed_at=item.completed_at,
        version_number=item.version_number,
        submission_version_id=item.submission_version_id,
        out_of_date=item.submission_version_id != current_version_id,
        statements=[StatementView(**statement) for statement in item.statements],
        passages=[
            PassageView(
                n=passage["n"], page_number=passage["page_number"], excerpt=passage["excerpt"]
            )
            for passage in item.passages
        ],
        model=item.model,
    )


@router.get("/submission-reviews/{case_id}/questions", response_model=QuestionsView)
def questions_route(case_id: UUID, principal: Reader, engine: EngineDependency) -> QuestionsView:
    """Your questions about this case's thesis, for any of its versions."""
    with rules(), engine.connect() as connection:
        source, items = asked_questions(connection, principal, case_id, now=utc_now())
    return QuestionsView(
        version_number=source.version_number,
        items=[_view(item, source.submission_version_id) for item in items],
    )


@router.post(
    "/submission-reviews/{case_id}/questions",
    response_model=QuestionView,
    status_code=status.HTTP_202_ACCEPTED,
)
def ask_route(
    case_id: UUID, body: QuestionRequest, principal: Reader, engine: EngineDependency
) -> QuestionView:
    """Ask about the exact version this case examines. A worker answers it.

    ``429 thesis_question_limited`` after 30 questions in an hour. Only the asker reads the
    question and its answer.
    """
    now = utc_now()
    with rules(), engine.begin() as connection:
        question_id = ask(connection, principal, case_id, body.question, now=now)
        source, items = asked_questions(connection, principal, case_id, now=now)
    created = next(item for item in items if item.id == question_id)
    return _view(created, source.submission_version_id)
