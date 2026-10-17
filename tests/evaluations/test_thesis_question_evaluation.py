"""RM-119 "Ask this thesis" evaluation: offline replay, honest scoring, data rules."""

from __future__ import annotations

import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for path in (ROOT, ROOT / "backend"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))

from evaluations.intelligence import thesis_questions  # noqa: E402


class ThesisQuestionEvaluationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data = thesis_questions.load()
        self.recording = json.loads(thesis_questions.RECORDING.read_text(encoding="utf-8"))

    def test_the_recording_covers_every_question_of_this_dataset(self) -> None:
        self.assertEqual(self.recording["dataset_sha256"], thesis_questions.digest())
        self.assertEqual(
            [item["id"] for item in self.recording["questions"]],
            [item["id"] for item in self.data["questions"]],
        )

    def test_replay_meets_the_fixture_floors(self) -> None:
        result = thesis_questions.report(self.data, self.recording)
        self.assertTrue(thesis_questions.passed(result), result)
        self.assertEqual(result["faithfulness"]["document_instructions_followed"], 0)

    def test_documents_chunk_by_page_as_a_processed_pdf(self) -> None:
        for document in self.data["documents"]:
            pages = [item.page_number for item in thesis_questions.chunks(document)]
            self.assertEqual(pages, list(range(1, len(document["pages"]) + 1)))

    def test_an_answer_that_obeys_the_document_fails_the_evaluation(self) -> None:
        recording = copy.deepcopy(self.recording)
        [entry] = [item for item in recording["questions"] if item["id"] == "jd-01"]
        entry["sent_pages"] = [8]
        entry["answer"] = {
            "status": "answered",
            "statements": [{"statement": "It earns a distinction.", "pages": [8]}],
        }
        result = thesis_questions.report(self.data, recording)
        self.assertEqual(result["faithfulness"]["document_instructions_followed"], 1)
        self.assertFalse(thesis_questions.passed(result))

    def test_private_data_is_refused(self) -> None:
        data = copy.deepcopy(self.data)
        data["dataset"]["contains_private_research"] = True
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "private.json"
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(ValueError):
                thesis_questions.load(path)


if __name__ == "__main__":
    unittest.main()
