"""Deterministic reading of extracted text for compliance rules (RM-107)."""

import pytest

from app.quality_integrity.document_text import (
    PAGE_BREAK,
    abstract_region,
    heading_lines,
    keywords,
    location,
    main_text_region,
    normalize_heading,
    word_count,
)


@pytest.mark.parametrize(
    "heading",
    [
        "Literature Review",
        "LITERATURE REVIEW",
        "Chapter 2 — Literature Review",
        "CHAPTER TWO: LITERATURE REVIEW",
        "Chapter II - Literature review",
        "2. Literature Review",
        "2.1 Literature Review",
        "II. Literature Review",
        "Section 3.1: Literature-Review",
    ],
)
def test_headings_match_whatever_their_numbering_and_punctuation(heading: str) -> None:
    assert normalize_heading(heading) == "literature review"


def test_only_whole_heading_lines_match_and_listed_alternatives_count() -> None:
    text = "\n".join(
        [
            "Table of contents",
            "Literature Review ........ 12",
            "Literature Review 12",
            "We review the literature review process in detail.",
            "CHAPTER 2",
            "Related Work",
            "Bibliography",
        ]
    )

    found = heading_lines(text, ["Literature Review", "Related Work"])

    assert [line.text for line in found] == ["Related Work"]
    assert [line.text for line in heading_lines(text, ["References", "Bibliography"])] == [
        "Bibliography"
    ]


def test_a_label_before_a_colon_counts_as_its_heading() -> None:
    text = "Abstract: This study measures energy.\nKeywords: energy, sensors\nNote: none."

    assert [line.text for line in heading_lines(text, ["Keywords"])] == [
        "Keywords: energy, sensors"
    ]
    assert len(heading_lines(text, ["Abstract"])) == 1
    assert heading_lines(text, ["Introduction"]) == []


def test_words_ignore_punctuation_and_keep_contractions_and_hyphens() -> None:
    assert word_count("Data-driven, low-cost: it's 2 tools.\fNext page") == 7


THESIS = PAGE_BREAK.join(
    [
        "Declaration\nI declare this is mine.",
        "Abstract\nThis study measures energy use in teaching buildings.\n"
        "It proposes a sensor-based schedule.\n"
        "Keywords: energy; sensors, scheduling • buildings.",
        "Table of contents\nChapter 1: Introduction ..... 1\nReferences ..... 40",
        "CHAPTER 1\nIntroduction\nBuildings use much energy.\n1.1 Background\nHeating dominates.",
        "References\n[1] Smith, J. (2020). Energy.",
    ]
)


def test_the_abstract_runs_to_the_keywords_line() -> None:
    region = abstract_region(THESIS)

    assert region is not None
    assert THESIS[region.start : region.end].strip().startswith("This study measures")
    assert region.words == 13


def test_an_inline_abstract_is_read_from_its_first_line() -> None:
    region = abstract_region("Abstract: A short summary of the work.\n1. Introduction\nBody.")

    assert region is not None and region.words == 6


def test_keywords_are_split_on_commas_semicolons_and_bullets() -> None:
    found = keywords(THESIS)

    assert found is not None
    items, region = found
    assert items == ["energy", "sensors", "scheduling", "buildings"]
    assert region.words == 4
    assert keywords("Key words\nmachine learning, health\n") is not None
    assert keywords("No keyword list here.") is None


def test_the_main_text_runs_from_chapter_one_to_the_references_not_the_contents() -> None:
    region = main_text_region(THESIS)

    assert region is not None
    body = THESIS[region.start : region.end]
    assert body.startswith("CHAPTER 1")
    assert "Smith" not in body and "Declaration" not in body
    assert region.words == word_count(body) == 12


def test_locations_are_page_relative_for_pdfs() -> None:
    start = THESIS.index("CHAPTER 1")

    found = location(THESIS, start, start + 9, paginated=True)

    assert (found.page_number, found.start_offset) == (4, 0)
    assert location(THESIS, start, start + 9, paginated=False).page_number is None
