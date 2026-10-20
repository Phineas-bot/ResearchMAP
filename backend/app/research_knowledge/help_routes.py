"""Questions about using ResearchMAP, answered from the user guide (RM-118, ADR-020)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field
from sqlalchemy import Engine

from app.identity.public import Principal, database_engine, require_principal, utc_now
from app.integrations.public import AIGateway
from app.research_knowledge.help import (
    HOURLY_LIMIT,
    MAX_QUESTION,
    MIN_QUESTION,
    HelpLimited,
    HelpUnavailable,
    ask_gateway,
    cached_answer,
    current_guide,
    reserve_ask,
    settle_ask,
    store_answer,
)
from app.system.problems import ApplicationProblem

router = APIRouter()

EngineDependency = Annotated[Engine, Depends(database_engine)]
SignedIn = Annotated[Principal, Depends(require_principal)]


def _gateway(request: Request) -> AIGateway:
    return request.app.state.ai_gateway


Gateway = Annotated[AIGateway, Depends(_gateway)]


class QuestionRequest(BaseModel):
    question: Annotated[str, Field(min_length=MIN_QUESTION, max_length=MAX_QUESTION)]


class SectionLink(BaseModel):
    id: str
    title: str


class HelpAnswerView(BaseModel):
    # answer: from the guide; not_covered: the guide doesn't say; about_account: the
    # question is about the person's own records, which the assistant can't see.
    kind: Literal["answer", "not_covered", "about_account"]
    # Plain text with **bold** for screen and button names, as the guide writes them.
    answer: str
    sections: list[SectionLink]
    guide_version: str
    # True when a stored answer to the same question on the same guide was reused.
    cached: bool


@router.post("/guide/questions", response_model=HelpAnswerView)
def ask_route(
    body: QuestionRequest, principal: SignedIn, engine: EngineDependency, gateway: Gateway
) -> HelpAnswerView:
    """Ask a question about using ResearchMAP. The answer comes only from the user guide.

    ``429 help_limited`` after 20 questions in an hour (``details.retry_after_minutes``);
    ``503 help_unavailable`` when AI is off (``details.reason`` is ``disabled``) or the
    provider failed. Nothing about the person's account is sent or read.
    """
    if not body.question.strip():
        message = "Write a question to ask."
        raise ApplicationProblem(
            422,
            "help_question_empty",
            message,
            {"field_errors": [{"field": "question", "message": message}]},
        )
    guide = current_guide()
    now = utc_now()
    try:
        with engine.begin() as connection:
            ask_id = reserve_ask(connection, principal.user_id, now=now)
            answer = cached_answer(connection, body.question, guide)
            if answer is not None:
                settle_ask(connection, ask_id, "cached")
    except HelpLimited as limited:
        raise ApplicationProblem(
            429,
            "help_limited",
            f"You have asked {HOURLY_LIMIT} questions in the last hour.",
            {"retry_after_minutes": limited.retry_after_minutes},
        ) from limited

    if answer is None:
        try:
            # Outside any transaction: a slow provider never holds a database connection.
            answer, provider, model = ask_gateway(gateway, body.question, guide)
        except HelpUnavailable as unavailable:
            # The reserved ask already reads unavailable.
            raise ApplicationProblem(
                503,
                "help_unavailable",
                "Asking is not available right now. The guide answers the same questions.",
                {"reason": unavailable.reason},
            ) from unavailable
        with engine.begin() as connection:
            store_answer(connection, body.question, answer, provider=provider, model=model, now=now)
            settle_ask(connection, ask_id, "answered")

    titles = {section.id: section.title for section in guide.sections}
    return HelpAnswerView(
        kind=answer.kind,
        answer=answer.answer,
        sections=[
            SectionLink(id=item, title=titles[item])
            for item in answer.section_ids
            if item in titles
        ],
        guide_version=answer.guide_version,
        cached=answer.cached,
    )
