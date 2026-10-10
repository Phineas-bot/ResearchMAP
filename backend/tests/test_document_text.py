"""Deterministic reading of extracted text for compliance rules (RM-107)."""

import pytest

from app.quality_integrity.document_text import (
    PAGE_BREAK,
    abstract_region,
    heading_lines,
    keywords,
    locations,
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

    [found] = locations(THESIS, start, start + 9, paginated=True)

    assert (found.page_number, found.start_offset, found.end_offset) == (4, 0, 9)
    [whole] = locations(THESIS, start, start + 9, paginated=False)
    assert (whole.page_number, whole.start_offset) == (None, start)


def test_a_stretch_across_pages_becomes_one_page_relative_span_per_page() -> None:
    region = main_text_region(THESIS)
    assert region is not None

    spans = locations(THESIS, region.start, region.end, paginated=True)

    # Chapter 1 fills page 4; the references heading starts page 5, where the text ends.
    assert [(span.page_number, span.start_offset) for span in spans] == [(4, 0)]
    pages = THESIS.split(PAGE_BREAK)
    abstract_to_chapter = locations(
        THESIS, THESIS.index("This study"), THESIS.index("Buildings use"), paginated=True
    )
    assert [span.page_number for span in abstract_to_chapter] == [2, 3, 4]
    for span in abstract_to_chapter:
        page = pages[(span.page_number or 1) - 1]
        assert 0 <= span.start_offset < span.end_offset <= len(page)


def test_contents_entries_split_from_their_page_numbers_are_not_headings() -> None:
    contents = PAGE_BREAK.join(
        [
            "Table of Contents\nLiterature Review\n12\nReferences\n40",
            "Introduction\nBody text here.",
        ]
    )
    split = "Contents list\nLiterature Review\n12\nMain body."

    assert heading_lines(contents, ["Literature Review"]) == []
    assert heading_lines(split, ["Literature Review"]) == []
    # The real heading after the contents page still counts.
    assert [line.text for line in heading_lines(contents, ["Introduction"])] == ["Introduction"]


def test_the_contents_page_never_starts_the_main_text_or_ends_it() -> None:
    document = PAGE_BREAK.join(
        [
            "Table of Contents\nIntroduction\nReferences",
            "Introduction\n" + " ".join(["body"] * 50),
            "References\n[1] Source.",
        ]
    )

    region = main_text_region(document)

    assert region is not None
    assert document[region.start :].startswith("Introduction\nbody")
    assert region.words == 51
