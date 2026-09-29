"""The deterministic metadata extractor (RM-033). These need no database."""

from app.documents_submissions.metadata_extraction import (
    ABSTRACT_MAX,
    PAGE_SEPARATOR,
    extract_metadata,
    normalize_keywords,
    pages_of,
)

PAGE_ONE = (
    "Occupancy-aware heating schedules\n"
    "Rui Researcher\n"
    "Abstract\n"
    "Campus buildings use most of the energy.\n"
    "Metering is monthly.\n"
    "Keywords: energy demand; Sensor networks, energy  Demand\n"
    "Introduction\n"
    "Heating dominates."
)


def by_field(text: str, page_count: int = 1) -> dict[str, dict[str, object]]:
    return {
        result.field: {
            "outcome": result.outcome,
            "confidence": result.confidence,
            "value": result.value,
            "keywords": result.keywords,
            "page": result.page_number,
            "span": (result.start_offset, result.end_offset),
        }
        for result in extract_metadata(text, page_count)
    }


def test_a_pdf_first_page_yields_all_three_fields_with_exact_spans() -> None:
    found = by_field(PAGE_ONE + PAGE_SEPARATOR + "References\n[1] Source", page_count=2)

    assert found["TITLE"] == {
        "outcome": "FOUND",
        "confidence": "POSITIONAL",
        "value": "Occupancy-aware heating schedules",
        "keywords": None,
        "page": 1,
        "span": (0, 33),
    }
    abstract = found["ABSTRACT"]
    assert (abstract["outcome"], abstract["confidence"], abstract["page"]) == (
        "FOUND",
        "LABELED",
        1,
    )
    assert abstract["value"] == "Campus buildings use most of the energy.\nMetering is monthly."
    keywords = found["KEYWORDS"]
    assert keywords["value"] == "energy demand; Sensor networks, energy  Demand"
    assert keywords["keywords"] == ("energy demand", "Sensor networks")
    # Every span slices exactly the reported value out of its page's text.
    for result in extract_metadata(PAGE_ONE, 1):
        assert result.start_offset is not None and result.end_offset is not None
        assert PAGE_ONE[result.start_offset : result.end_offset] == result.value


def test_labels_win_and_missing_fields_are_not_found() -> None:
    text = "University of Example\nTitle: Low-cost air sensors\nMethods\nWe measured."

    found = by_field(text, page_count=0)

    assert found["TITLE"]["confidence"] == "LABELED"
    assert found["TITLE"]["value"] == "Low-cost air sensors"
    assert found["TITLE"]["page"] is None
    for field in ("ABSTRACT", "KEYWORDS"):
        assert found[field] == {
            "outcome": "NOT_FOUND",
            "confidence": "NOT_APPLICABLE",
            "value": None,
            "keywords": None,
            "page": None,
            "span": (None, None),
        }


def test_an_abstract_on_its_label_line_stops_at_the_next_heading_and_is_capped() -> None:
    inline = by_field("Report\nAbstract: Short summary here.\nMore of it.\nMethods\nSteps.")
    long = by_field("Report\nAbstract\n" + "word " * 2000 + "\nResults\nDone.")

    assert inline["ABSTRACT"]["value"] == "Short summary here.\nMore of it."
    value = long["ABSTRACT"]["value"]
    assert isinstance(value, str)
    assert len(value) <= ABSTRACT_MAX
    assert "Results" not in value


def test_headings_and_labels_are_never_taken_as_the_title() -> None:
    found = by_field("Abstract\nText of the abstract.\nKeywords: one, two")

    assert found["TITLE"]["value"] == "Text of the abstract."
    assert by_field("Introduction\n42\n")["TITLE"]["outcome"] == "NOT_FOUND"


def test_keywords_are_normalized_without_losing_the_original() -> None:
    assert normalize_keywords(["  Energy   demand ", "energy demand.", "", "IoT"]) == (
        "Energy demand",
        "IoT",
    )
    found = by_field("Report\nIndex terms — IoT · Edge computing • iot")
    assert found["KEYWORDS"]["value"] == "IoT · Edge computing • iot"
    assert found["KEYWORDS"]["keywords"] == ("IoT", "Edge computing")


def test_page_text_holding_the_separator_is_searched_as_one_text() -> None:
    assert pages_of("a" + PAGE_SEPARATOR + "b", 2) == [(1, "a"), (2, "b")]
    assert pages_of("a" + PAGE_SEPARATOR + "b" + PAGE_SEPARATOR + "c", 2) == [
        (None, "a" + PAGE_SEPARATOR + "b" + PAGE_SEPARATOR + "c")
    ]
