"""The IT faculty's final-submission standards from the thesis guide (RM-108)."""

import importlib.util
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, PASSWORD, body
from conftest import AppFactory
from research_support import Actor, grant
from sqlalchemy import Engine, text

from app.documents_submissions.public import ComplianceSource
from app.identity.public import utc_now
from app.organization.public import create_faculty
from app.quality_integrity.compliance import evaluate_rules
from app.quality_integrity.document_text import PAGE_BREAK
from app.quality_integrity.standards import _validate_rules  # pyright: ignore[reportPrivateUsage]

REPOSITORY = Path(__file__).resolve().parents[2]
DEFINITION = REPOSITORY / "docs" / "standards" / "it-faculty-final-submissions.json"
LOADER = REPOSITORY / "tools" / "load_standards.py"

pytestmark = pytest.mark.skipif(
    not DEFINITION.exists(), reason="the repository's docs are outside this checkout"
)


def definition() -> dict[str, Any]:
    return json.loads(DEFINITION.read_text(encoding="utf-8"))


def rules_for(code: str) -> tuple[dict[str, Any], ...]:
    [standard] = [
        item for item in definition()["standards"] if item["submission_requirement_code"] == code
    ]
    return tuple(standard["rules"])


def words(count: int, word: str = "word") -> str:
    return " ".join([word] * count)


def thesis(
    *,
    abstract_words: int,
    keywords: str = "energy, sensors, scheduling, buildings, IoT",
    body_words: int,
    literature: str = "CHAPTER 2 — LITERATURE REVIEW AND THEORETICAL STUDY",
) -> str:
    """A thesis laid out as the guide asks, with sizes to test against the table."""
    per_chapter = body_words // 5
    return PAGE_BREAK.join(
        [
            "Declaration\nI declare this work is my own.",
            "Acknowledgements\nThanks to my supervisor.",
            f"Abstract\n{words(abstract_words)}\nKeywords: {keywords}",
            "Table of Contents\nChapter 1 General Introduction ..... 1",
            "List of Figures\nFigure 1.1 Context ..... 2",
            "List of Tables\nTable 2.1 Literature ..... 9",
            "List of Acronyms and Abbreviations\nIoT Internet of Things",
            f"CHAPTER 1: GENERAL INTRODUCTION\n{words(per_chapter)}",
            f"{literature}\n{words(per_chapter)}",
            f"Chapter 3 — Research Methodology, Tools, and System Design\n{words(per_chapter)}",
            f"Chapter 4: Implementation and System Evaluation\n{words(per_chapter)}",
            f"Chapter 5 – Conclusion and Perspectives\n{words(per_chapter)}",
            "References\n[1] Hevner, A. (2004). Design science.",
        ]
    )


def source(text_value: str, pages: int) -> ComplianceSource:
    return ComplianceSource(
        submission_version_id=uuid4(),
        submission_id=uuid4(),
        research_work_id=uuid4(),
        faculty_id=uuid4(),
        research_type="BSC_PROJECT",
        submission_requirement_code="FINAL_REPORT",
        media_type="application/pdf",
        source_sha256="a" * 64,
        submitted_at=None,
        processing_run_id=uuid4(),
        text_sha256="b" * 64,
        page_count=pages,
        sections=(),
        references=(),
        text=text_value,
    )


def outcomes(found: tuple[Any, ...]) -> dict[str, tuple[str, str]]:
    return {item.rule_id: (item.outcome, item.severity) for item in found}


def test_the_definition_covers_it_final_submissions_only_and_every_rule_is_valid() -> None:
    loaded = definition()

    assert loaded["faculty_code"] == "IT"
    assert [
        (item["research_type"], item["submission_requirement_code"]) for item in loaded["standards"]
    ] == [
        ("BSC_PROJECT", "FINAL_REPORT"),
        ("MASTERS_THESIS", "MASTER_THESIS"),
        ("FACULTY_RESEARCH", "RESEARCH_OUTPUT"),
    ]
    for standard in loaded["standards"]:
        _validate_rules(standard["rules"], 1)
        # No minimum reference count (owner decision, 2026-10-09).
        assert "MIN_REFERENCE_COUNT" not in {rule["type"] for rule in standard["rules"]}


def test_a_bachelors_report_that_follows_the_guide_passes_every_rule() -> None:
    found = evaluate_rules(
        source(thesis(abstract_words=200, body_words=10_000), pages=55),
        rules_for("FINAL_REPORT"),
    )

    assert {outcome for outcome, _ in outcomes(found).values()} == {"PASS"}


def test_a_bachelors_report_breaking_the_guide_fails_with_the_tables_severities() -> None:
    found = outcomes(
        evaluate_rules(
            source(
                thesis(
                    abstract_words=320,
                    keywords="energy, sensors, scheduling",
                    body_words=5_000,
                    literature="Chapter 2: Background",
                ),
                pages=90,
            ),
            rules_for("FINAL_REPORT"),
        )
    )

    assert found["chapter-literature-review"] == ("FAIL", "ERROR")
    assert found["abstract-length"] == ("FAIL", "WARNING")  # above 250
    assert found["keyword-count"] == ("FAIL", "ERROR")  # below 5
    assert found["main-text-length"] == ("FAIL", "ERROR")  # below 8,000
    assert found["pages"] == ("FAIL", "WARNING")  # above 80
    assert found["references"] == ("PASS", "ERROR")


def test_a_masters_thesis_is_held_to_its_own_limits() -> None:
    rules = rules_for("MASTER_THESIS")
    # A good Bachelor's abstract is too short for a Master's thesis.
    short = outcomes(
        evaluate_rules(source(thesis(abstract_words=200, body_words=20_000), 70), rules)
    )
    long = outcomes(
        evaluate_rules(source(thesis(abstract_words=280, body_words=20_000), 140), rules)
    )

    assert short["abstract-length"] == ("FAIL", "ERROR")
    assert long["abstract-length"] == ("PASS", "ERROR")
    # Longer than 120 pages is allowed ("60–120+"); shorter than 60 is not.
    assert long["pages"] == ("PASS", "ERROR")
    assert outcomes(
        evaluate_rules(source(thesis(abstract_words=280, body_words=20_000), 50), rules)
    )["pages"] == ("FAIL", "ERROR")


def test_missing_preliminary_lists_are_warnings_not_errors() -> None:
    bare = thesis(abstract_words=200, body_words=10_000)
    for heading in ("List of Figures", "List of Tables", "Acknowledgements"):
        bare = bare.replace(heading, "Notes")

    found = outcomes(evaluate_rules(source(bare, 55), rules_for("FINAL_REPORT")))

    assert found["list-of-figures"] == ("FAIL", "WARNING")
    assert found["list-of-tables"] == ("FAIL", "WARNING")
    assert found["acknowledgements"] == ("FAIL", "WARNING")


def test_a_faculty_research_output_follows_the_article_structure() -> None:
    article = "\n".join(
        [
            f"Abstract: {words(180)}",
            "Index Terms: IoT, intrusion detection, deep learning, edge computing",
            f"I. INTRODUCTION\n{words(500)}",
            f"II. RELATED WORK\n{words(500)}",
            f"III. MATERIALS AND METHODS\n{words(500)}",
            f"IV. RESULTS AND DISCUSSION\n{words(500)}",
            f"V. CONCLUSION AND FUTURE WORK\n{words(200)}",
            "REFERENCES\n[1] A. Author, Title, 2025.",
        ]
    )
    found = outcomes(
        evaluate_rules(
            replace(source(article, 9), research_type="FACULTY_RESEARCH"),
            rules_for("RESEARCH_OUTPUT"),
        )
    )

    assert {outcome for outcome, _ in found.values()} == {"PASS"}


# --- Loading through the API, as the IT dean ---------------------------------------------


def _loader() -> ModuleType:
    spec = importlib.util.spec_from_file_location("load_standards", LOADER)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look their module up while it loads.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _client_transport(client: Any) -> Callable[[str, str, Any, dict[str, str]], tuple[int, Any]]:
    def send(method: str, path: str, payload: Any, headers: dict[str, str]) -> tuple[int, Any]:
        response = client.request(method, path, json=payload, headers=headers)
        return response.status_code, response.json() if response.content else None

    return send


@pytest.mark.postgres
def test_the_it_dean_loads_and_activates_the_standards_once(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    with database.begin() as connection:
        faculty = create_faculty(
            connection, code="IT", name="Faculty of Information Technology", now=utc_now()
        )
    grant(app_factory, people["mathematician"], "faculty_administrator", faculty_id=faculty.id)
    loader = _loader()
    starts = utc_now() + timedelta(minutes=5)

    def run() -> list[str]:
        session = loader.Session(_client_transport(app_factory()))
        loader.sign_in_as_dean(session, "mathematician@researchmap.test", PASSWORD, "IT")
        report = loader.Report()
        loader.load(session, definition(), effective_at=starts, report=report)
        return report.lines

    first = run()
    again = run()

    assert len(first) == 3 and all("validated and activated" in line for line in first)
    assert len(again) == 3 and all("already in force; unchanged" in line for line in again)
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")
    listed = body(dean.client.get(f"{API}/standard-profiles?faculty_id={faculty.id}"))["items"]
    assert {
        (item["scope"]["submission_requirement_code"], item["status"], item["version"])
        for item in listed
    } == {
        ("FINAL_REPORT", "VALIDATED", 1),
        ("MASTER_THESIS", "VALIDATED", 1),
        ("RESEARCH_OUTPUT", "VALIDATED", 1),
    }
    assert all(item["activation"] is not None for item in listed)
    with database.connect() as connection:
        actors = set(
            connection.execute(
                text(
                    "SELECT DISTINCT actor_user_id FROM audit_records "
                    "WHERE action LIKE 'standard%' OR resource_type LIKE 'standard%'"
                )
            ).scalars()
        )
    assert actors == {people["mathematician"]}
