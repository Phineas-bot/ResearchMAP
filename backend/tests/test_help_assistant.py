"""Questions about using ResearchMAP, answered only from the user guide (RM-118, ADR-020)."""

import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor
from sqlalchemy import Engine, select

from app.identity.public import utc_now
from app.integrations.public import (
    AIGateway,
    GatewayConfiguration,
    ProviderCall,
    ProviderReply,
)
from app.research_knowledge.help import HOURLY_LIMIT
from app.research_knowledge.tables import help_answers, help_questions

pytestmark = pytest.mark.postgres

QUESTION = "How do I send a draft back for corrections?"


@dataclass
class ScriptedProvider:
    reply: Callable[[ProviderCall], object]
    name: str = "fake-local"
    locality: str = "local"
    adapter_version: str = "fake-v1"
    model: str = "fake-model"
    model_revision: str = "rev-1"
    calls: list[ProviderCall] = field(default_factory=list[ProviderCall])

    def complete(self, call: ProviderCall, timeout_seconds: float) -> ProviderReply:
        self.calls.append(call)
        return ProviderReply(
            content=json.dumps(self.reply(call)),
            model=self.model,
            model_revision=self.model_revision,
        )


def gateway(provider: ScriptedProvider) -> AIGateway:
    return AIGateway(provider, GatewayConfiguration(max_attempts=1, retry_backoff_seconds=0))  # type: ignore[arg-type]


def answers(call: ProviderCall) -> dict[str, Any]:
    return {
        "kind": "answer",
        "answer": "Open **Supervision**, then choose **Request corrections** with a rationale.",
        "source_references": ["guide_section:supervisors", "guide_section:submit"],
    }


def ask(actor: Actor, question: str = QUESTION) -> Any:
    return actor.client.post(
        f"{API}/guide/questions", json={"question": question}, headers=csrf(actor.me)
    )


def test_a_signed_in_person_gets_a_cited_answer_once_then_from_the_cache(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    provider = ScriptedProvider(answers)
    person = Actor(app_factory(ai_gateway=gateway(provider)), "researcher")

    first = ask(person)
    assert first.status_code == 200, first.text
    answer = body(first)
    assert answer["kind"] == "answer"
    assert "Request corrections" in answer["answer"]
    assert answer["sections"] == [
        {"id": "supervisors", "title": "Supervise and examine"},
        {"id": "submit", "title": "Carry out your research work"},
    ]
    assert answer["cached"] is False

    # The model saw every guide section and the question, the question as personal data.
    [call] = provider.calls
    references = [item.reference for item in call.inputs]
    assert "guide_section:supervisors" in references
    assert references[-1] == "question:asked"
    assert call.inputs[-1].text == QUESTION

    # The same question, worded a little differently, comes from the cache.
    again = ask(person, "  how do i SEND a draft back for corrections  ")
    assert body(again)["cached"] is True
    assert body(again)["answer"] == answer["answer"]
    assert len(provider.calls) == 1

    # No question text is stored anywhere.
    with database.connect() as connection:
        stored = connection.execute(select(help_answers)).mappings().all()
        log = connection.execute(select(help_questions)).mappings().all()
    assert len(stored) == 1 and "draft back" not in json.dumps(
        [dict(row) for row in stored], default=str
    )
    assert [row["outcome"] for row in log] == ["answered", "cached"]


def test_an_answer_that_cites_nothing_in_the_guide_is_not_given(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    def invents(call: ProviderCall) -> dict[str, Any]:
        # Cites only the question itself: nothing from the guide supports the answer.
        return {
            "kind": "answer",
            "answer": "Email the rector and pay the fee.",
            "source_references": ["question:asked"],
        }

    person = Actor(app_factory(ai_gateway=gateway(ScriptedProvider(invents))), "researcher")
    reply = body(ask(person, "How do I pay my fees?"))
    assert reply["kind"] == "not_covered"
    assert reply["sections"] == []
    assert "rector" not in reply["answer"]


def test_questions_about_ones_own_records_are_redirected(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    def account(call: ProviderCall) -> dict[str, Any]:
        return {
            "kind": "about_account",
            "answer": "I can't see your account. The reason is on the proposal's page.",
            "source_references": ["guide_section:propose"],
        }

    person = Actor(app_factory(ai_gateway=gateway(ScriptedProvider(account))), "researcher")
    reply = body(ask(person, "Why was my proposal rejected?"))
    assert reply["kind"] == "about_account"
    assert [section["id"] for section in reply["sections"]] == ["propose"]


def test_visitors_cannot_ask_and_ai_off_says_so(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    app = app_factory(ai_gateway=AIGateway.disabled())
    visitor = app.post(f"{API}/guide/questions", json={"question": QUESTION})
    assert visitor.status_code in {401, 403}

    person = Actor(app_factory(ai_gateway=AIGateway.disabled()), "researcher")
    off = ask(person)
    assert off.status_code == 503
    assert body(off)["error"]["code"] == "help_unavailable"
    assert body(off)["error"]["details"]["reason"] == "disabled"


def test_twenty_questions_an_hour_then_a_wait(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    provider = ScriptedProvider(answers)
    person = Actor(app_factory(ai_gateway=gateway(provider)), "researcher")
    for _ in range(HOURLY_LIMIT):
        assert ask(person).status_code == 200
    limited = ask(person)
    assert limited.status_code == 429
    assert body(limited)["error"]["code"] == "help_limited"
    assert 1 <= body(limited)["error"]["details"]["retry_after_minutes"] <= 61
    # Another person is not affected.
    assert ask(Actor(app_factory(ai_gateway=gateway(provider)), "coordinator")).status_code == 200


def test_questions_must_have_words(app_factory: AppFactory, people: dict[str, UUID]) -> None:
    person = Actor(app_factory(ai_gateway=gateway(ScriptedProvider(answers))), "researcher")
    assert ask(person, "  ").status_code == 422
    assert ask(person, "x" * 501).status_code == 422


def test_simultaneous_questions_cannot_pass_the_hourly_limit_together(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    def slow(call: ProviderCall) -> object:
        # The provider is slow, so every question is in flight at once.
        time.sleep(0.5)
        return answers(call)

    provider = ScriptedProvider(slow)
    actors = [Actor(app_factory(ai_gateway=gateway(provider)), "researcher") for _ in range(4)]
    with database.begin() as connection:
        for _ in range(HOURLY_LIMIT - 1):
            connection.execute(
                help_questions.insert().values(
                    id=uuid4(),
                    user_id=people["researcher"],
                    asked_at=utc_now() - timedelta(minutes=5),
                    outcome="answered",
                )
            )
    codes: list[int] = []
    start = threading.Barrier(len(actors))

    def ask_once(actor: Actor, number: int) -> None:
        start.wait()
        codes.append(ask(actor, f"How do I find question number {number}?").status_code)

    threads = [
        threading.Thread(target=ask_once, args=(actor, number))
        for number, actor in enumerate(actors)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)
    # One place was left in the hour: exactly one of four simultaneous questions takes it.
    assert sorted(codes) == [200, 429, 429, 429]
    assert len(provider.calls) == 1
