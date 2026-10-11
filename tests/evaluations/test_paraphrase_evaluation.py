"""RM-106 paraphrase evaluation: offline replay, honest tuning, data rules."""

from __future__ import annotations

import copy
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from app.quality_integrity.paraphrase import THRESHOLDS  # noqa: E402
from evaluations.intelligence import paraphrase  # noqa: E402
from evaluations.intelligence.paraphrase import (  # noqa: E402
    FLOOR_TEST_MACRO_F1,
    FLOOR_TEST_PARAPHRASE_RECALL,
)


class ParaphraseEvaluationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = paraphrase.load()
        self.recording = json.loads(paraphrase.RECORDING.read_text(encoding="utf-8"))

    def test_replay_reports_every_split_and_meets_the_fixture_floors(self) -> None:
        result = paraphrase.report(self.data, self.recording, THRESHOLDS)

        pairs = result["pairs"]
        self.assertEqual(set(pairs["test"]["labels"]), set(paraphrase.LABELS))
        self.assertEqual(
            pairs["tune"]["pairs"] + pairs["test"]["pairs"], len(paraphrase.pairs(self.data))
        )
        self.assertGreaterEqual(pairs["test"]["macro_f1"], FLOOR_TEST_MACRO_F1)
        self.assertGreaterEqual(
            pairs["test"]["labels"]["paraphrase"]["recall"], FLOOR_TEST_PARAPHRASE_RECALL
        )
        # Every error is listed for qualitative analysis, with its scores.
        for error in pairs["errors"]:
            self.assertNotEqual(error["expected"], error["predicted"])
            self.assertEqual(
                set(error["scores"]), {"word_overlap", "cosine", "confirmation", "entailment"}
            )
        document = result["document"]
        self.assertEqual(document["pieces_total"], len(self.data["documents"]["target"]))
        self.assertLessEqual(document["coverage"], 1.0)
        self.assertEqual(result["embedding_model"]["name"], "BAAI/bge-m3")
        self.assertEqual(result["confirmation_model"]["name"], "BAAI/bge-reranker-v2-m3")

    def test_tuning_never_looks_at_the_held_out_split(self) -> None:
        tuned = paraphrase.tune(self.data, self.recording, THRESHOLDS)
        scrambled = copy.deepcopy(self.recording)
        labelled = paraphrase.pairs(self.data)
        for pair, score in zip(labelled, scrambled["pairs"], strict=True):
            if pair.split == "test":
                score.update(word_overlap=0.0, cosine=0.0, confirmation=0.0, entailment=0.0)
        self.assertEqual(paraphrase.tune(self.data, scrambled, THRESHOLDS), tuned)

    def test_only_synthetic_data_without_private_research_is_evaluated(self) -> None:
        private = copy.deepcopy(self.data)
        private["dataset"]["contains_private_research"] = True
        path = ROOT / "evaluations" / "intelligence" / "datasets" / "_private-test.json"
        try:
            path.write_text(json.dumps(private), encoding="utf-8")
            with self.assertRaises(ValueError):
                paraphrase.load(path)
        finally:
            path.unlink(missing_ok=True)

    def test_a_recording_of_another_dataset_version_is_refused(self) -> None:
        stale = dict(self.recording, dataset_sha256="0" * 64)
        with self.assertRaises(ValueError):
            paraphrase.report(self.data, stale, THRESHOLDS)


if __name__ == "__main__":
    unittest.main()
