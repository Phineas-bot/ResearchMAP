from __future__ import annotations

import copy
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from evaluations.intelligence.runner import (
    EvaluationDataError,
    evaluate_manifest,
    load_json,
)

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = ROOT / "evaluations" / "intelligence" / "datasets" / "synthetic-v1.json"
CONFIGURATION = ROOT / "evaluations" / "intelligence" / "configurations" / "baseline-v1.json"
CAPABILITIES = {
    "extraction",
    "retrieval",
    "overlap",
    "similarity",
    "classification",
    "explanation",
}


class IntelligenceEvaluationContractTests(unittest.TestCase):
    def report(self) -> dict[str, object]:
        return evaluate_manifest(
            MANIFEST,
            CONFIGURATION,
            code_revision="test-revision",
            command="python tools/evaluate_intelligence.py",
        )

    def test_every_capability_has_reproducibility_and_error_slice_evidence(
        self,
    ) -> None:
        report = self.report()

        self.assertEqual(set(report["capabilities"]), CAPABILITIES)
        for name, result in report["capabilities"].items():
            with self.subTest(capability=name):
                evidence = result["evidence"]
                self.assertEqual(evidence["dataset"]["version"], "1.0.0")
                self.assertEqual(evidence["configuration"]["version"], "1.0.0")
                self.assertEqual(evidence["code_revision"], "test-revision")
                self.assertEqual(evidence["command"], "python tools/evaluate_intelligence.py")
                self.assertGreater(result["cases"]["success"], 0)
                self.assertGreater(result["cases"]["failure"], 0)
                self.assertTrue(result["aggregate_metrics"])
                self.assertGreaterEqual(len(result["error_slices"]), 1)
                self.assertIn("wall_time_ms", result["measurement"])
                self.assertIn("peak_python_kib", result["measurement"])

    def test_dataset_is_versioned_synthetic_and_contains_no_private_research(
        self,
    ) -> None:
        manifest = load_json(MANIFEST)
        dataset = manifest["dataset"]

        self.assertEqual(dataset["authorization"], "synthetic")
        self.assertFalse(dataset["contains_private_research"])
        self.assertTrue(dataset["version"])
        self.assertTrue(dataset["provenance"])
        self.assertTrue(dataset["limitations"])

        encoded_report = json.dumps(self.report())
        self.assertNotIn("Solar Microgrids for Rural Clinics", encoded_report)

    def test_private_or_unapproved_data_is_rejected_before_evaluation(self) -> None:
        manifest = load_json(MANIFEST)
        configuration = load_json(CONFIGURATION)
        unsafe = copy.deepcopy(manifest)
        unsafe["dataset"]["authorization"] = "unknown"
        unsafe["dataset"]["contains_private_research"] = True

        with self.assertRaisesRegex(EvaluationDataError, "synthetic or approved anonymized"):
            evaluate_manifest(
                unsafe,
                configuration,
                code_revision="test-revision",
                command="test command",
            )

    def test_regression_floor_failure_is_reported_without_becoming_a_workflow_threshold(
        self,
    ) -> None:
        manifest = load_json(MANIFEST)
        configuration = load_json(CONFIGURATION)
        strict = copy.deepcopy(configuration)
        strict["regression_floors"]["classification"]["micro_f1"] = 1.01

        report = evaluate_manifest(
            manifest,
            strict,
            code_revision="test-revision",
            command="test command",
        )

        self.assertFalse(report["passed"])
        self.assertEqual(report["regressions"][0]["capability"], "classification")
        self.assertEqual(report["regressions"][0]["metric"], "micro_f1")
        self.assertEqual(
            report["threshold_policy"],
            "fixture regression only; never a workflow signal",
        )

    def test_report_can_be_serialized_as_stable_machine_readable_json(self) -> None:
        encoded = json.dumps(self.report(), sort_keys=True, allow_nan=False)
        decoded = json.loads(encoded)

        self.assertEqual(decoded["schema_version"], 1)
        self.assertEqual(decoded["suite"], "researchmap-intelligence-evaluation")

    def test_classification_reports_macro_micro_f1_and_per_label_confusion(
        self,
    ) -> None:
        classification = self.report()["capabilities"]["classification"]

        self.assertEqual(classification["aggregate_metrics"]["micro_f1"], 0.571429)
        self.assertEqual(classification["aggregate_metrics"]["macro_f1"], 0.4)
        self.assertEqual(
            classification["confusion_matrix"]["Health Informatics"],
            {
                "true_positive": 0,
                "false_positive": 0,
                "false_negative": 1,
                "true_negative": 1,
            },
        )
        self.assertEqual(
            classification["confusion_matrix"]["Mobile Computing"],
            {
                "true_positive": 0,
                "false_positive": 1,
                "false_negative": 0,
                "true_negative": 1,
            },
        )

    def test_retrieval_and_similarity_invoke_production_boundaries(self) -> None:
        backend = str(ROOT / "backend")
        if backend not in sys.path:
            sys.path.insert(0, backend)
        from app.quality_integrity import similarity_evidence as production_evidence
        from app.research_knowledge import ranking as production_ranking

        with (
            patch.object(
                production_ranking,
                "hybrid_score",
                wraps=production_ranking.hybrid_score,
            ) as retrieval_boundary,
            patch.object(
                production_ranking,
                "rank_chunk_vectors",
                wraps=production_ranking.rank_chunk_vectors,
            ) as similarity_boundary,
            patch.object(
                production_evidence,
                "materialize_similarity_evidence",
                wraps=production_evidence.materialize_similarity_evidence,
            ) as evidence_boundary,
        ):
            self.report()

        self.assertGreater(retrieval_boundary.call_count, 0)
        self.assertEqual(similarity_boundary.call_count, 2)
        self.assertEqual(evidence_boundary.call_count, 2)

    def test_evaluation_is_read_only_for_dataset_and_configuration(self) -> None:
        manifest = load_json(MANIFEST)
        configuration = load_json(CONFIGURATION)
        original_manifest = copy.deepcopy(manifest)
        original_configuration = copy.deepcopy(configuration)

        evaluate_manifest(
            manifest,
            configuration,
            code_revision="test-revision",
            command="test command",
        )

        self.assertEqual(manifest, original_manifest)
        self.assertEqual(configuration, original_configuration)

    def test_documented_cli_runs_from_the_repository_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            completed = subprocess.run(
                [
                    sys.executable,
                    "tools/evaluate_intelligence.py",
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            self.assertTrue(json.loads(output.read_text(encoding="utf-8"))["passed"])

    def test_cli_records_exact_replayable_argv_with_whitespace_paths(self) -> None:
        with tempfile.TemporaryDirectory(prefix="rm090 command ") as directory:
            root = Path(directory)
            dataset = root / "dataset with spaces.json"
            configuration = root / "configuration with spaces.json"
            output = root / "report with spaces.json"
            shutil.copy2(MANIFEST, dataset)
            shutil.copy2(CONFIGURATION, configuration)

            completed = subprocess.run(
                [
                    sys.executable,
                    "tools/evaluate_intelligence.py",
                    "--configuration",
                    str(configuration),
                    "--dataset",
                    str(dataset),
                    "--output",
                    str(output),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )

            self.assertEqual(completed.returncode, 0, completed.stderr)
            report = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(report["command_argv"][0], sys.executable)
            self.assertEqual(report["command_argv"][2:4], ["--configuration", str(configuration)])
            self.assertEqual(report["command_argv"][4:6], ["--dataset", str(dataset)])
            # The display command uses the platform's own quoting (cmd.exe or POSIX shell).
            for path in (dataset, configuration):
                quoted = f'"{path}"' if os.name == "nt" else shlex.quote(str(path))
                self.assertIn(quoted, report["command"])

    def test_cli_rejects_output_that_aliases_dataset_or_configuration(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = root / "dataset.json"
            configuration = root / "configuration.json"
            dataset_hard_link = root / "dataset-report.json"
            shutil.copy2(MANIFEST, dataset)
            shutil.copy2(CONFIGURATION, configuration)
            original_dataset = dataset.read_bytes()
            original_configuration = configuration.read_bytes()

            direct_alias = subprocess.run(
                [
                    sys.executable,
                    "tools/evaluate_intelligence.py",
                    "--dataset",
                    str(dataset),
                    "--configuration",
                    str(configuration),
                    "--output",
                    str(configuration),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )
            os.link(dataset, dataset_hard_link)
            hard_link_alias = subprocess.run(
                [
                    sys.executable,
                    "tools/evaluate_intelligence.py",
                    "--dataset",
                    str(dataset),
                    "--configuration",
                    str(configuration),
                    "--output",
                    str(dataset_hard_link),
                ],
                cwd=ROOT,
                check=False,
                capture_output=True,
                text=True,
            )

            self.assertNotEqual(direct_alias.returncode, 0)
            self.assertIn("must not alias", direct_alias.stderr)
            self.assertNotEqual(hard_link_alias.returncode, 0)
            self.assertIn("must not alias", hard_link_alias.stderr)
            self.assertEqual(dataset.read_bytes(), original_dataset)
            self.assertEqual(configuration.read_bytes(), original_configuration)


if __name__ == "__main__":
    unittest.main()
