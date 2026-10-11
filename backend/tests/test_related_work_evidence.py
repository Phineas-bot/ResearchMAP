"""Deterministic parts of related-work checks: text, terms, ranking, embedders, evaluation."""

import math
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy.dialects import postgresql

from app.intelligence.embeddings import (
    EmbedderProvider,
    HashingEmbedder,
    ModelUnavailableError,
    OnnxEmbedder,
    OnnxReranker,
)
from app.intelligence.model import (
    BASELINE_MODEL,
    MODEL_BUILDS,
    RERANKER_MODEL,
    TOKENIZER_FILE,
    WEIGHTS_FILE,
)
from app.research_knowledge import evidence
from app.research_knowledge.evaluate import evaluate, load_fixture
from app.research_knowledge.vector import Vector

NOW = datetime(2026, 9, 27, tzinfo=UTC)


def candidate(
    number: int,
    *,
    topic: float | None = 0.5,
    method: float | None = 0.5,
    keywords: float = 0.0,
    saved_at: datetime = NOW,
) -> evidence.Candidate:
    identifier = UUID(int=number)
    return evidence.Candidate(identifier, identifier, saved_at, topic, method, keywords)


def test_topic_text_joins_title_and_abstract_and_normalizes_space() -> None:
    assert evidence.topic_text("  Campus  energy. ", "Sensors\nper room.") == (
        "Campus energy. Sensors per room"
    )
    assert evidence.topic_text("Only a title", "   ") == "Only a title"
    assert evidence.method_text("  ") == ""


def test_keyword_overlap_ignores_case_and_keeps_the_checked_order() -> None:
    shared, overlap = evidence.keyword_overlap(
        ["Sensor networks", "energy demand", "IoT"], ["energy  demand", "sensor networks", "cost"]
    )

    assert shared == ["sensor networks", "energy demand"]
    assert overlap == pytest.approx(2 / 4)
    assert evidence.keyword_overlap([], []) == ([], 0.0)


def test_shared_terms_prefer_two_word_terms_in_the_checked_texts_order() -> None:
    checked = (
        "Federated learning for rural clinic records. Rural clinics keep patient records apart."
    )
    other = "Hospitals cannot share patient records, so we study federated learning in clinics."

    assert evidence.shared_terms(checked, other) == [
        "federated learning",
        "patient records",
        "clinic",
    ]


def test_shared_terms_skip_generic_words_and_keep_acronyms() -> None:
    assert evidence.shared_terms("This project uses IoT sensors", "We use IoT sensors") == [
        "IoT sensors"
    ]
    assert evidence.shared_terms("A research study", "Another research study") == []
    assert evidence.shared_terms("Sentiment analysis of tweets", "Sentiment analysis") == [
        "sentiment analysis"
    ]
    assert evidence.shared_terms("the university's buildings", "university buildings") == [
        "university buildings"
    ]


def test_shared_terms_are_limited() -> None:
    words = "alpha bravo, charlie delta, echo foxtrot, golf hotel, india juliet"

    assert len(evidence.shared_terms(words, words)) == evidence.MAX_TERMS


def test_similarity_is_floored_at_zero_and_capped_at_one() -> None:
    assert evidence.similarity(-0.2) == 0.0
    assert evidence.similarity(1.0000001) == 1.0
    assert evidence.similarity(0.42) == 0.42


def test_the_score_weights_topic_then_method_then_keywords() -> None:
    assert candidate(1, topic=1.0, method=0.0).score == pytest.approx(0.6)
    assert candidate(1, topic=0.0, method=1.0).score == pytest.approx(0.3)
    assert candidate(1, topic=0.0, method=0.0, keywords=1.0).score == pytest.approx(0.1)
    # Missing text counts as nothing rather than failing the check.
    assert candidate(1, topic=None, method=None).score == 0.0


def test_ranking_orders_by_score_then_newer_revision_then_identifier() -> None:
    older = NOW - timedelta(days=1)
    ranked = evidence.rank(
        [
            candidate(1, topic=0.2),
            candidate(2, topic=0.9),
            candidate(3, topic=0.5, saved_at=older),
            candidate(4, topic=0.5),
            candidate(6, topic=0.5, saved_at=older),
            candidate(5, topic=0.1),
        ]
    )

    assert [item.version_id.int for item in ranked] == [2, 4, 3, 6, 1]


def test_the_hashing_embedder_is_deterministic_and_unit_length() -> None:
    embedder = HashingEmbedder()
    first, again, related, unrelated = embedder.embed(
        [
            "campus electricity sensors buildings",
            "campus electricity sensors buildings",
            "electricity demand in campus buildings",
            "library book recommendations",
        ]
    )

    assert first == again
    assert math.isclose(sum(value * value for value in first), 1.0)
    assert sum(a * b for a, b in zip(first, related, strict=True)) > sum(
        a * b for a, b in zip(first, unrelated, strict=True)
    )


def test_the_real_models_refuse_missing_or_altered_weights(tmp_path: Path) -> None:
    for model in (OnnxEmbedder, OnnxReranker):
        with pytest.raises(ModelUnavailableError, match="missing"):
            model(tmp_path)
    (tmp_path / WEIGHTS_FILE).write_bytes(b"not the pinned weights")
    (tmp_path / TOKENIZER_FILE).write_text("{}", encoding="utf-8")
    for model in (OnnxEmbedder, OnnxReranker):
        with pytest.raises(ModelUnavailableError, match="checksum"):
            model(tmp_path)


def test_the_provider_loads_once_and_remembers_a_failure() -> None:
    loads: list[str] = []

    def working() -> HashingEmbedder:
        loads.append("load")
        return HashingEmbedder()

    def broken() -> HashingEmbedder:
        loads.append("broken")
        raise RuntimeError("disk error")

    provider = EmbedderProvider(working)
    assert provider.get() is provider.get()
    failing = EmbedderProvider(broken)
    for _ in range(2):
        with pytest.raises(ModelUnavailableError, match="could not be loaded"):
            failing.get()
    assert loads == ["load", "broken"]


def test_the_vector_type_round_trips_pgvector_text() -> None:
    column = Vector(3)
    dialect = postgresql.dialect()
    bind = column.bind_processor(dialect)
    result = column.result_processor(dialect, None)

    assert column.get_col_spec() == "vector(3)"
    assert bind([0.5, -1.0, 2.5e-05]) == "[0.5,-1.0,2.5e-05]"
    assert result("[0.5,-1,2.5e-05]") == [0.5, -1.0, 2.5e-05]
    assert bind(None) is None and result(None) is None
    with pytest.raises(ValueError, match="expected 3 dimensions"):
        bind([1.0])


def test_the_models_are_pinned() -> None:
    # ADR-018: BGE-M3 for every embedding, the BGE reranker for confirmation.
    assert BASELINE_MODEL.name == "BAAI/bge-m3"
    assert BASELINE_MODEL.dimensions == 1024
    assert RERANKER_MODEL.name == "BAAI/bge-reranker-v2-m3"
    for spec in (BASELINE_MODEL, RERANKER_MODEL):
        assert len(spec.revision) == 40
        assert len(spec.weights_sha256) == 64
        assert spec.weights_sha256 != "0" * 64
    for build in MODEL_BUILDS:
        assert build.sources
        for source in build.sources:
            assert len(source.sha256) == 64 and source.sha256 != "0" * 64, source.path


def test_evaluation_scores_a_perfect_ranking_as_one() -> None:
    def proposal(key: str, group: str, text: str) -> dict[str, Any]:
        return {
            "id": key,
            "group": group,
            "research_type": "BSC_PROJECT",
            "title": text,
            "abstract": text,
            "keywords": [],
            "methodology_summary": text,
        }

    fixture = {
        "name": "tiny",
        "proposals": [
            proposal("a1", "a", "glacier melt water rivers"),
            proposal("a2", "a", "glacier melt water rivers"),
            proposal("b1", "b", "violin concert acoustics hall"),
            proposal("b2", "b", "violin concert acoustics hall"),
            proposal("c1", "c", "tax policy households income"),
        ],
    }

    result = evaluate(HashingEmbedder(), fixture)

    assert (result.queries, result.recall_at_5, result.mrr, result.misses) == (4, 1.0, 1.0, ())


def test_the_fixed_fixture_is_well_formed() -> None:
    fixture = load_fixture()
    proposals = fixture["proposals"]
    groups: dict[str, int] = {}
    for proposal in proposals:
        groups[proposal["group"]] = groups.get(proposal["group"], 0) + 1

    assert fixture["name"] == "overlap-fixture-v1"
    assert len({proposal["id"] for proposal in proposals}) == len(proposals) == 21
    assert sorted(size for size in groups.values() if size > 1) == [3] * 6
    result = evaluate(HashingEmbedder(), fixture)
    assert result.queries == 18
    assert 0.0 <= result.recall_at_5 <= 1.0 and 0.0 < result.mrr <= 1.0
