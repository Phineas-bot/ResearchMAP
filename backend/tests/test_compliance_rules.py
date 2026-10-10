"""Range rules and tolerant headings in the compliance engine (RM-107)."""

from dataclasses import replace
from typing import Any, cast
from uuid import uuid4

import pytest

from app.documents_submissions.public import ComplianceSource
from app.quality_integrity.compliance import ENGINE_VERSION, evaluate_rules
from app.quality_integrity.document_text import PAGE_BREAK
from app.quality_integrity.standards import (
    StandardRuleError,
    _validate_rules,  # pyright: ignore[reportPrivateUsage]
)

ABSTRACT = " ".join(["word"] * 120)
TEXT = PAGE_BREAK.join(
    [
        f"Abstract\n{ABSTRACT}\nKeywords: energy, sensors, scheduling",
        "CHAPTER ONE: GENERAL INTRODUCTION\n" + " ".join(["body"] * 300),
        "Chapter 2 — Related Work\n" + " ".join(["body"] * 200),
        "Bibliography\n[1] Smith, J. (2020). Energy.",
    ]
)


def source(**changes: Any) -> ComplianceSource:
    base = ComplianceSource(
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
        page_count=4,
        sections=(),
        references=(),
        text=TEXT,
    )
    return replace(base, **changes)


def ranged(kind: str, **limits: int) -> dict[str, Any]:
    return {"id": kind.lower(), "type": kind, "title": kind.title(), **limits}


def test_below_the_minimum_is_an_error_and_above_the_maximum_a_warning() -> None:
    rules = (
        ranged("PDF_PAGE_COUNT", minimum=40),
        ranged("ABSTRACT_WORD_COUNT", minimum=150, maximum=300),
        ranged("KEYWORD_COUNT", minimum=3, maximum=2),
        ranged("MAIN_TEXT_WORD_COUNT", maximum=10_000),
    )
    # A minimum above a maximum is refused when a standard is saved; the engine still
    # reports the lower limit first.
    found = evaluate_rules(source(), rules)

    assert [(item.outcome, item.severity) for item in found] == [
        ("FAIL", "ERROR"),
        ("FAIL", "ERROR"),
        ("FAIL", "WARNING"),
        ("PASS", "WARNING"),
    ]
    assert found[0].actual_value == {"count": 4}
    assert found[1].actual_value == {"count": 120}
    assert found[2].actual_value == {
        "count": 3,
        "keywords": ["energy", "sensors", "scheduling"],
    }
    # Chapter one to the bibliography: two four-word chapter headings and 500 body words.
    assert found[3].actual_value == {"count": 508}
    [span] = cast(list[dict[str, Any]], found[1].evidence["spans"])
    assert span["page_number"] == 1
    assert found[1].advisory_evidence is True and found[0].advisory_evidence is False
    assert ENGINE_VERSION == "researchmap-compliance-v2"


def test_within_the_range_passes_and_missing_evidence_is_not_evaluated() -> None:
    within = evaluate_rules(source(), (ranged("ABSTRACT_WORD_COUNT", minimum=100, maximum=150),))
    assert (within[0].outcome, within[0].severity) == ("PASS", "ERROR")

    missing = evaluate_rules(
        source(text="Just a body with no headings."),
        (
            ranged("ABSTRACT_WORD_COUNT", minimum=1),
            ranged("KEYWORD_COUNT", minimum=1),
            ranged("MAIN_TEXT_WORD_COUNT", minimum=1),
        ),
    )
    assert [(item.outcome, item.actual_value["reason"]) for item in missing] == [
        ("NOT_EVALUATED", "abstract_not_found"),
        ("NOT_EVALUATED", "keywords_not_found"),
        ("NOT_EVALUATED", "main_text_start_not_found"),
    ]
    no_text = evaluate_rules(source(text=""), (ranged("KEYWORD_COUNT", minimum=1),))
    assert no_text[0].actual_value == {"reason": "text_unavailable"}


def test_required_sections_match_tolerantly_and_accept_listed_alternatives() -> None:
    rules = (
        {
            "id": "literature",
            "type": "REQUIRED_SECTION",
            "severity": "ERROR",
            "title": "Literature review",
            "section_title": "Literature Review",
            "alternatives": ["Related Work"],
        },
        {
            "id": "references",
            "type": "REQUIRED_SECTION",
            "severity": "ERROR",
            "title": "References",
            "section_title": "References",
            "alternatives": ["Bibliography"],
        },
        {
            "id": "acknowledgements",
            "type": "REQUIRED_SECTION",
            "severity": "WARNING",
            "title": "Acknowledgements",
            "section_title": "Acknowledgements",
        },
    )

    found = evaluate_rules(source(), rules)

    assert [item.outcome for item in found] == ["PASS", "PASS", "FAIL"]
    assert found[0].expected_value == {
        "section_title": "Literature Review",
        "alternatives": ["Related Work"],
    }
    [span] = cast(list[dict[str, Any]], found[0].evidence["spans"])
    assert (span["page_number"], span["start_offset"]) == (3, 0)


@pytest.mark.parametrize(
    ("rule", "message"),
    [
        (ranged("KEYWORD_COUNT"), "needs a minimum, a maximum or both"),
        ({**ranged("KEYWORD_COUNT", minimum=1), "severity": "ERROR"}, "no other fields"),
        (ranged("KEYWORD_COUNT", minimum=5, maximum=3), "minimum can't be above its maximum"),
        (ranged("MAIN_TEXT_WORD_COUNT", minimum=-1), "between 0 and 1,000,000"),
        (
            {
                "id": "x",
                "type": "REQUIRED_SECTION",
                "severity": "ERROR",
                "title": "X",
                "section_title": "X",
                "alternatives": ["A"] * 11,
            },
            "up to 10 other titles",
        ),
    ],
)
def test_invalid_rules_are_refused(rule: dict[str, Any], message: str) -> None:
    with pytest.raises(StandardRuleError, match=message):
        _validate_rules([rule], 1)


def test_valid_range_rules_and_alternatives_are_accepted() -> None:
    _validate_rules(
        [
            ranged("PDF_PAGE_COUNT", minimum=40, maximum=120),
            ranged("ABSTRACT_WORD_COUNT", maximum=300),
            {
                "id": "references",
                "type": "REQUIRED_SECTION",
                "severity": "ERROR",
                "title": "References",
                "section_title": "References",
                "alternatives": ["Bibliography"],
            },
        ],
        1,
    )
