"""Pure steps of paraphrase similarity v2 (RM-106, ADR-018): no database, no models."""

import numpy as np
import pytest

from app.intelligence.embeddings import HashingEntailment, HashingReranker
from app.quality_integrity.document_text import PAGE_BREAK
from app.quality_integrity.paraphrase import (
    Candidate,
    LabelledPair,
    Thresholds,
    boilerplate,
    coverage,
    for_confirmation,
    group_by_source,
    label,
    shortlist,
)
from app.quality_integrity.pieces import guess_language, normalized_digest, pieces, word_overlap

THRESHOLDS = Thresholds(
    verbatim_overlap=0.8,
    paraphrase_score=0.5,
    entailment_score=0.6,
    related_cosine=0.6,
    shortlist_size=2,
    shortlist_cosine=0.3,
    confirmation_cap=3,
    boilerplate_documents=3,
    boilerplate_share=0.5,
)

THESIS = (
    "Declaration\n"
    "I declare that this work is my own and has not been submitted elsewhere.\n"
    "\n"
    "Chapter 1 Introduction\n"
    "Occupancy sensors were used to schedule heating in lecture halls, e.g. the main\n"
    "hall. This reduced the campus energy de-\n"
    "mand by 18 percent over one semester.\n"
    "It failed. Then it worked again because Dr. Smith fixed the sensors in the north wing.\n"
    "\n"
    "Figure 3: Energy use per week\n"
    "1.2 Methods\n"
    "Des capteurs de présence ont servi à programmer le chauffage des amphithéâtres.\n"
    f"{PAGE_BREAK}"
    "The second page continues with a sentence long enough to be compared with others.\n"
    "References\n"
    "Smith, J. (2020). A paper about heating systems in universities and colleges.\n"
)


def test_pieces_are_sentences_of_the_main_text_with_exact_locations() -> None:
    found = pieces(THESIS, paginated=True)

    assert [item.text for item in found] == [
        "Occupancy sensors were used to schedule heating in lecture halls, e.g. the main hall.",
        "This reduced the campus energy demand by 18 percent over one semester.",
        "It failed. Then it worked again because Dr. Smith fixed the sensors in the north wing.",
        "Des capteurs de présence ont servi à programmer le chauffage des amphithéâtres.",
        "The second page continues with a sentence long enough to be compared with others.",
    ]
    # Front matter, the caption, the numbered heading and the references are left out.
    assert [item.ordinal for item in found] == [1, 2, 3, 4, 5]
    assert [item.page_number for item in found] == [1, 1, 1, 1, 2]
    first, *_, last = found
    assert THESIS[first.start : first.end].startswith("Occupancy sensors")
    assert last.page_start == 0
    assert [item.language for item in found] == ["en", "en", "en", "fr", "en"]
    # The same wording gives the same digest, whatever the case or punctuation.
    assert first.normalized_sha256 == normalized_digest(first.text.upper().replace(",", ""))


def test_pieces_cover_the_whole_text_without_an_introduction_and_skip_fragments() -> None:
    found = pieces(
        "Too short.\nA whole sentence that is long enough to compare here.\n", paginated=False
    )

    assert [item.text for item in found] == [
        "Too short. A whole sentence that is long enough to compare here."
    ]
    assert found[0].page_number is None
    assert pieces("1234 5678 9012 3456 7890 1234 5678.\n", paginated=False) == []


def test_word_overlap_rewards_copied_wording_not_shared_words_in_another_order() -> None:
    original = "Occupancy sensors were used to schedule heating in lecture halls."
    assert word_overlap(original, original.upper()) == 1.0
    assert word_overlap(original, "Occupancy sensors were used to schedule the heating.") > 0.7
    assert word_overlap(original, "Halls in lecture heating schedule to used were sensors.") < 0.3
    assert word_overlap(original, "Something else entirely about buses.") == 0.0


def test_language_guess_needs_evidence() -> None:
    assert guess_language("The sensors were used in the halls of the campus.") == "en"
    assert guess_language("Les capteurs ont été utilisés dans les salles du campus.") == "fr"
    assert guess_language("LoRa 868 MHz") == "und"


def _unit(*values: float) -> list[float]:
    vector = np.array(values, dtype=np.float32)
    return list(vector / np.linalg.norm(vector))


def test_shortlist_keeps_the_nearest_sources_above_the_minimum_in_blocks() -> None:
    targets = np.array([_unit(1, 0, 0), _unit(0, 1, 0)], dtype=np.float32)
    sources = np.array(
        [_unit(1, 0.1, 0), _unit(0, 0, 1), _unit(1, 0.5, 0), _unit(0.2, 1, 0)], dtype=np.float32
    )

    found = shortlist(targets, sources, size=2, minimum=0.3)

    assert [(item.target, item.source) for item in found] == [(0, 0), (0, 2), (1, 3), (1, 2)]
    assert found[0].cosine > found[1].cosine
    assert shortlist(targets, sources[:0], size=2, minimum=0.0) == []
    assert shortlist(targets, sources, size=2, minimum=0.999) == []


def test_shortlist_is_exact_across_blocks(monkeypatch: pytest.MonkeyPatch) -> None:
    import app.quality_integrity.paraphrase as paraphrase

    rng = np.random.default_rng(7)
    targets = rng.normal(size=(5, 8)).astype(np.float32)
    sources = rng.normal(size=(40, 8)).astype(np.float32)
    targets /= np.linalg.norm(targets, axis=1, keepdims=True)
    sources /= np.linalg.norm(sources, axis=1, keepdims=True)
    whole = shortlist(targets, sources, size=3, minimum=-1.0)
    monkeypatch.setattr(paraphrase, "_BLOCK_ROWS", 7)
    assert shortlist(targets, sources, size=3, minimum=-1.0) == whole


def test_confirmation_takes_the_most_similar_up_to_the_cap() -> None:
    candidates = [
        Candidate(0, 1, 0.5),
        Candidate(1, 0, 0.9),
        Candidate(0, 0, 0.9),
        Candidate(2, 2, 0.7),
    ]

    assert for_confirmation(candidates, 3) == [
        Candidate(0, 0, 0.9),
        Candidate(1, 0, 0.9),
        Candidate(2, 2, 0.7),
    ]


@pytest.mark.parametrize(
    ("overlap", "score", "entailment", "cosine", "expected"),
    [
        (0.8, None, None, 0.0, "verbatim"),
        (0.79, 0.5, 0.6, 0.0, "paraphrase"),
        # Confirmed, but one passage doesn't entail the other: a different claim.
        (0.79, 0.9, 0.59, 0.6, "related_topic"),
        (0.79, 0.9, None, 0.6, "related_topic"),
        (0.79, 0.49, 0.9, 0.6, "related_topic"),
        (0.79, None, None, 0.6, "related_topic"),
        (0.79, None, None, 0.59, None),
        (0.1, 0.49, 0.9, 0.59, None),
    ],
)
def test_labels_at_each_threshold(
    overlap: float,
    score: float | None,
    entailment: float | None,
    cosine: float,
    expected: str | None,
) -> None:
    found = label(
        overlap=overlap, score=score, entailment=entailment, cosine=cosine, thresholds=THRESHOLDS
    )
    assert found == expected


def test_boilerplate_is_wording_shared_by_enough_documents() -> None:
    documents = {
        "a": ["declaration", "a-own"],
        "b": ["declaration", "b-own"],
        "c": ["declaration", "shared-pair"],
        "d": ["shared-pair", "d-own"],
    }
    # Needs at least 3 documents and half of them: only the declaration qualifies.
    assert boilerplate(documents, THRESHOLDS) == frozenset({"declaration"})
    assert boilerplate({}, THRESHOLDS) == frozenset()


def _pair(ordinal: int, source: str, kind: str, score: float, start: int, end: int) -> LabelledPair:
    return LabelledPair(ordinal, source, kind, score, start, end)  # type: ignore[arg-type]


def test_coverage_merges_overlapping_spans_and_ignores_related_topics() -> None:
    pairs = [
        _pair(1, "x", "verbatim", 0.9, 0, 50),
        _pair(2, "y", "paraphrase", 0.7, 40, 100),
        _pair(3, "y", "related_topic", 0.65, 100, 200),
    ]
    assert coverage(pairs, 400) == 0.25
    assert coverage(pairs, 0) == 0.0
    assert coverage([], 400) == 0.0


def test_one_group_per_source_strongest_first_with_its_best_pairs() -> None:
    pairs = [
        _pair(1, "related-only", "related_topic", 0.9, 300, 320),
        *(
            _pair(10 + n, "paraphrased", "paraphrase", 0.5 + n / 100, n * 10, n * 10 + 10)
            for n in range(7)
        ),
        _pair(2, "copied", "verbatim", 0.95, 500, 520),
    ]

    groups = group_by_source(pairs, 1000)

    assert [group.source_research_work_id for group in groups] == [
        "copied",
        "paraphrased",
        "related-only",
    ]
    copied, paraphrased, related = groups
    assert (copied.strongest, copied.coverage, copied.shown) == ("verbatim", 0.02, (2,))
    assert paraphrased.pair_count == 7
    assert paraphrased.shown == (16, 15, 14, 13, 12)  # Five, highest score first.
    assert paraphrased.coverage == 0.07
    assert (related.strongest, related.coverage) == ("related_topic", 0.0)


def test_the_hashing_reranker_is_a_deterministic_stand_in() -> None:
    reranker = HashingReranker()
    same, unrelated = reranker.score(
        [
            ("Sensors schedule heating", "sensors SCHEDULE heating"),
            ("Sensors schedule heating", "Buses carry passengers"),
        ]
    )
    assert (same, unrelated) == (1.0, 0.0)


def test_the_hashing_entailment_is_directional() -> None:
    model = HashingEntailment()
    contained, extended = model.entails(
        [
            ("Sensors schedule heating", "Sensors schedule heating in every lecture hall"),
            ("Sensors schedule heating in every lecture hall", "Sensors schedule heating"),
        ]
    )
    assert contained == 1.0
    assert extended == 0.5


def test_explanations_lose_input_references_the_model_wrote_into_them() -> None:
    from app.quality_integrity.similarity_v2 import readable_explanation

    text = (
        "Both passages describe surveys (submission_version:abc-1/piece:1, "
        "submission_version:def-2/match:1). However, submission_version:abc-1/piece:1 "
        "measures outcomes ."
    )
    assert readable_explanation(text) == (
        "Both passages describe surveys. However, measures outcomes."
    )
    assert readable_explanation("Plain text stays as it is.") == "Plain text stays as it is."
