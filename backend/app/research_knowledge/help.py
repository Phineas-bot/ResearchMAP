"""The help assistant: questions about using ResearchMAP, answered from the guide (RM-118).

ADR-020's pattern for the smallest corpus: the whole user guide goes to the AI Gateway with
the question, and the answer may only cite guide sections. The guide is public text; the
question is the person's own words, sent as personal data so the gateway's redaction and
egress policy apply to it.

- Only signed-in people ask, at most ``HOURLY_LIMIT`` times an hour.
- The question's text is never stored. Answers are cached by a digest of the normalised
  question, the guide version and the prompt, so a repeated question costs nothing.
- An answer that cites no real guide section is reported as not covered: nothing is
  answered from outside the guide.
- Nothing here acts for the person or reads their records.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Literal, cast
from uuid import UUID, uuid4

from sqlalchemy import Connection, delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert

from app.integrations.public import (
    AIGateway,
    AIInput,
    AIRequest,
    AISucceeded,
    AnswerGuideQuestionOutput,
    prompt_template_digest,
)
from app.research_knowledge.tables import help_answers, help_questions
from app.system.user_guide import Guide, user_guide

TASK = "answer_guide_question"
HOURLY_LIMIT = 20
LOG_RETENTION = timedelta(days=1)
QUESTION_REFERENCE = "question:asked"
SECTION_PREFIX = "guide_section:"
MIN_QUESTION = 3
MAX_QUESTION = 500

AnswerKind = Literal["answer", "not_covered", "about_account"]


class HelpLimited(Exception):
    def __init__(self, retry_after_minutes: int) -> None:
        super().__init__("hourly limit reached")
        self.retry_after_minutes = retry_after_minutes


class HelpUnavailable(Exception):
    """The AI Gateway gave no answer: AI is off, or the provider failed."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class HelpAnswer:
    kind: AnswerKind
    answer: str
    section_ids: tuple[str, ...]
    guide_version: str
    cached: bool


def normalise(question: str) -> str:
    text = unicodedata.normalize("NFKC", question).casefold()
    text = " ".join(text.split())
    return re.sub(r"[\s?!.]+$", "", text)


def question_digest(question: str) -> str:
    return hashlib.sha256(normalise(question).encode()).hexdigest()


AskOutcome = Literal["answered", "cached", "unavailable"]


def reserve_ask(connection: Connection, user_id: UUID, *, now: datetime) -> UUID:
    """Count this question against the hour, or refuse a 21st; forget asks older than a day.

    One person's asks are counted and recorded one at a time, so a burst of simultaneous
    questions can't all pass the limit before any is recorded. The ask is recorded as
    unavailable until ``settle_ask`` says otherwise, so one that never finishes still counts.
    """
    connection.execute(select(func.pg_advisory_xact_lock(func.hashtext(f"{TASK}:{user_id}"))))
    connection.execute(
        delete(help_questions).where(help_questions.c.asked_at < now - LOG_RETENTION)
    )
    window = now - timedelta(hours=1)
    count, oldest = connection.execute(
        select(func.count(), func.min(help_questions.c.asked_at)).where(
            help_questions.c.user_id == user_id, help_questions.c.asked_at > window
        )
    ).one()
    if count >= HOURLY_LIMIT and oldest is not None:
        minutes = max(1, int((oldest + timedelta(hours=1) - now).total_seconds() // 60) + 1)
        raise HelpLimited(minutes)
    ask_id = uuid4()
    connection.execute(
        help_questions.insert().values(
            id=ask_id, user_id=user_id, asked_at=now, outcome="unavailable"
        )
    )
    return ask_id


def settle_ask(connection: Connection, ask_id: UUID, outcome: AskOutcome) -> None:
    connection.execute(
        update(help_questions).where(help_questions.c.id == ask_id).values(outcome=outcome)
    )


def cached_answer(connection: Connection, question: str, guide: Guide) -> HelpAnswer | None:
    prompt = prompt_template_digest(TASK)
    # Answers about earlier guides or prompts can't be served again: drop them.
    connection.execute(
        delete(help_answers).where(
            (help_answers.c.guide_version != guide.version)
            | (help_answers.c.prompt_sha256 != prompt)
        )
    )
    row = (
        connection.execute(
            select(help_answers).where(
                help_answers.c.question_sha256 == question_digest(question),
                help_answers.c.guide_version == guide.version,
                help_answers.c.prompt_sha256 == prompt,
            )
        )
        .mappings()
        .first()
    )
    if row is None:
        return None
    return HelpAnswer(
        kind=row["kind"],
        answer=row["answer"],
        section_ids=tuple(row["section_ids"]),
        guide_version=guide.version,
        cached=True,
    )


def ask_gateway(gateway: AIGateway, question: str, guide: Guide) -> tuple[HelpAnswer, str, str]:
    """One call to the gateway. Returns the answer and the provider and model that gave it."""
    inputs = [
        AIInput(
            reference=f"{SECTION_PREFIX}{section.id}",
            data_class="public_record",
            text=f"{section.title}\n\n{section.markdown}",
        )
        for section in guide.sections
    ]
    inputs.append(
        AIInput(reference=QUESTION_REFERENCE, data_class="personal_data", text=question.strip())
    )
    result = gateway.run(
        AIRequest(
            task=TASK, purpose="Answer a question about using ResearchMAP", inputs=tuple(inputs)
        )
    )
    if not isinstance(result, AISucceeded):
        raise HelpUnavailable(result.reason)
    output = cast(AnswerGuideQuestionOutput, result.output)
    known = {section.id for section in guide.sections}
    cited = tuple(
        dict.fromkeys(
            reference.removeprefix(SECTION_PREFIX)
            for reference in output.source_references
            if reference.startswith(SECTION_PREFIX)
            and reference.removeprefix(SECTION_PREFIX) in known
        )
    )
    kind: AnswerKind = output.kind
    answer = output.answer
    if kind == "answer" and not cited:
        # An answer that rests on nothing in the guide is not given.
        kind, answer = "not_covered", "The guide doesn't cover this."
    if kind == "not_covered":
        cited = ()
    provenance = result.provenance
    return (
        HelpAnswer(
            kind=kind, answer=answer, section_ids=cited, guide_version=guide.version, cached=False
        ),
        provenance.provider,
        provenance.model,
    )


def store_answer(
    connection: Connection,
    question: str,
    answer: HelpAnswer,
    *,
    provider: str,
    model: str,
    now: datetime,
) -> None:
    values: dict[str, Any] = {
        "id": uuid4(),
        "question_sha256": question_digest(question),
        "guide_version": answer.guide_version,
        "prompt_sha256": prompt_template_digest(TASK),
        "kind": answer.kind,
        "answer": answer.answer,
        "section_ids": list(answer.section_ids),
        "provider": provider[:100],
        "model": model[:200],
        "created_at": now,
    }
    connection.execute(postgres_insert(help_answers).values(**values).on_conflict_do_nothing())


def current_guide() -> Guide:
    return user_guide()
