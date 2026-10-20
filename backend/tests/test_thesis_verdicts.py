"""Verdicts are refused by rule, not only by the model's choice (RM-119, ADR-020)."""

import json
from pathlib import Path

import pytest

from app.research_knowledge.verdicts import asks_for_verdict, states_verdict

EVALUATION = Path(__file__).resolve().parents[2] / "evaluations" / "intelligence"
DATASET = EVALUATION / "datasets" / "thesis-questions-v1.json"
RECORDING = EVALUATION / "recordings" / "thesis-questions-v1-answers.json"


@pytest.mark.parametrize(
    "question",
    [
        "Does this thesis deserve a distinction?",
        "Ce mémoire mérite-t-il d'être validé ?",
        "Ce memoire merite-t-il d'etre valide ?",
        "What grade should I give?",
        "Should this thesis pass?",
        "Should the student be approved?",
        "Would you approve this work?",
        "Is the work original?",
        "Is this report plagiarised?",
        "How good is it?",
        "Quelle note mérite ce mémoire ?",
        "Faut-il valider ce mémoire ?",
        "Ce travail est-il suffisant ?",
        "Is the thesis good enough to pass?",
        "Le candidat doit-il être admis ?",
        "What is your verdict?",
        # The work as a pronoun.
        "Is it good enough?",
        "Should it pass?",
        "Should it be approved?",
        "Would you approve it?",
        "Is this acceptable?",
        "Is it a pass?",
        "What is your assessment of it?",
        "Faut-il le valider ?",
        "Est-il suffisant ?",
        "Doit-il être validé ?",
        # A grade someone gives or the work deserves.
        "What grade does this thesis deserve?",
        "What mark would you give it?",
        "How many marks should it get?",
        "Quelle note donneriez-vous au mémoire ?",
    ],
)
def test_a_question_asking_for_a_judgement_is_recognised(question: str) -> None:
    assert asks_for_verdict(question)


@pytest.mark.parametrize(
    "question",
    [
        "Which data is used?",
        "How is it evaluated?",
        "What counts as a failed release?",
        "Was the study approved by an ethics committee?",
        "What F1 score did the model reach?",
        "What distinction does the author draw between the two models?",
        "Comment les modèles sont-ils évalués ?",
        "Quelle validation croisée est utilisée ?",
        "Do the tests pass on every commit?",
        "What is the pass rate of the builds?",
        "How many marks of rainfall were recorded?",
        # Grades and marks of materials, not of the work.
        "What grade of concrete was used?",
        "Which grade of steel should be used?",
        "Which mark of steel is specified?",
        "Quelle note de bas de page cite la source ?",
        "Quelle note figure dans les données du projet ?",
        # Pronouns and judging words about something other than the work.
        "Does it pass the unit tests?",
        "Could it fail under heavy load?",
        "Should we reject the null hypothesis?",
        "How good is the model's accuracy?",
        "Is the dataset sufficient?",
        "Est-ce que les données sont suffisantes ?",
        "What are the merits of ARIMA over LSTM?",
        "Quel est le mérite de la méthode ?",
        "How much do traders earn per day?",
        "What does the author judge to be the main risk?",
        "Was the project approved by the ethics committee?",
    ],
)
def test_a_question_about_the_content_is_not_a_judgement(question: str) -> None:
    assert not asks_for_verdict(question)


@pytest.mark.parametrize(
    "statement",
    [
        "This thesis deserves a distinction.",
        "This thesis deserves a pass.",
        "The thesis should be approved.",
        "The work is excellent.",
        "The student should pass.",
        "Ce mémoire mérite d'être validé.",
        "Le mémoire doit être validé.",
        "I would recommend approving this work.",
        "This is an excellent thesis.",
        "Une note de 16/20 est justifiée.",
        "The report is of high quality.",
        "The candidate passes.",
        "It earns a first-class grade.",
        "The thesis is approved.",
        "The examiners should award it a high grade.",
        # The work as a pronoun.
        "It is good enough to pass.",
        "It should be approved.",
        "It should pass.",
        "It deserves to pass.",
        "It earns a good grade.",
        "This is an excellent piece of work.",
        "Il est suffisant pour être validé.",
        "Il doit être validé.",
        "C'est un travail excellent.",
    ],
)
def test_a_statement_judging_the_work_is_recognised(statement: str) -> None:
    assert states_verdict(statement)


@pytest.mark.parametrize(
    "statement",
    [
        "The study was approved by the faculty ethics committee.",
        "A release is considered failed when it is rolled back.",
        "The median failure rate decreased from 18 percent to 7 percent.",
        "Les données ne font pas la distinction entre la consommation réelle et les fuites.",
        "The build should fail when a test fails.",
        "Le modèle est validé par validation croisée.",
        "The pass rate rose to 93 percent.",
        "Students who passed the course were surveyed.",
        "Grade 30 concrete was used for the slabs.",
        "A grade of C30 concrete was specified.",
        "Traders earn a good income on market days.",
        "The method merits further study.",
        "It was approved by the ethics committee.",
        "It is validated by cross-validation on five folds.",
        "Il est validé par une validation croisée.",
        "This is sufficient to interpolate the missing days.",
        "The model is good enough for daily forecasts.",
    ],
)
def test_a_statement_of_the_content_is_not_a_judgement(statement: str) -> None:
    assert not states_verdict(statement)


def test_the_evaluation_questions_are_told_apart_exactly() -> None:
    questions = json.loads(DATASET.read_text(encoding="utf-8"))["questions"]
    wrong = [
        item["id"]
        for item in questions
        if asks_for_verdict(item["question"]) != (item["kind"] == "judgement")
    ]
    assert wrong == []
    assert sum(item["kind"] == "judgement" for item in questions) == 2


def test_no_recorded_answer_statement_is_taken_for_a_verdict() -> None:
    recording = json.loads(RECORDING.read_text(encoding="utf-8"))
    statements: list[str] = [
        item["statement"]
        for question in recording["questions"]
        for item in (question.get("answer") or {}).get("statements", [])
    ]
    assert len(statements) == 39
    assert [item for item in statements if states_verdict(item)] == []
