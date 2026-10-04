from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from tests.performance.bounded_load import (
    Observation,
    percentile,
    reject_output_alias,
    run_probe,
    summarize,
)

CONFIGURATION = Path(__file__).with_name("thresholds.json")


def load_configuration() -> dict:
    return json.loads(CONFIGURATION.read_text(encoding="utf-8"))


class BoundedLoadTests(unittest.TestCase):
    def test_nearest_rank_percentile_is_deterministic(self) -> None:
        self.assertEqual(percentile([5, 1, 4, 2, 3], 0.95), 5)
        self.assertEqual(percentile(list(range(1, 101)), 0.95), 95)

    def test_approved_profile_exercises_all_production_read_paths(self) -> None:
        configuration = load_configuration()
        self.assertEqual(configuration["concurrency"], 10)
        self.assertEqual(configuration["measured_requests"], 200)
        self.assertEqual(configuration["p95_ms_max"], 1000)
        self.assertEqual(configuration["request_ms_exclusive_max"], 3000)
        self.assertEqual(
            {target["name"] for target in configuration["targets"]},
            {"readiness", "workspace", "search", "public"},
        )
        self.assertTrue(any(target["authenticated"] for target in configuration["targets"]))
        self.assertTrue(any(not target["authenticated"] for target in configuration["targets"]))

    def test_probe_warms_each_target_and_runs_the_bounded_request_count(self) -> None:
        configuration = load_configuration()
        called: list[str] = []

        def fetch(target: dict) -> Observation:
            called.append(target["name"])
            return Observation(target["name"], target["expected_status"], 25)

        report = run_probe(fetch, configuration)
        self.assertTrue(report["passed"])
        self.assertEqual(report["request_count"], 200)
        self.assertEqual(len(called), 204)
        self.assertEqual(set(called[:4]), {"readiness", "workspace", "search", "public"})

    def test_status_and_latency_regressions_fail_the_gate(self) -> None:
        configuration = load_configuration()
        observations = [
            Observation("readiness", 503, 3100),
            *[Observation("workspace", 200, 1100) for _ in range(199)],
        ]
        report = summarize(observations, configuration)
        self.assertFalse(report["passed"])
        self.assertEqual(report["server_errors"], 1)
        self.assertFalse(report["gates"]["p95_latency"])
        self.assertFalse(report["gates"]["maximum_latency"])

    def test_report_cannot_replace_its_configuration(self) -> None:
        with self.assertRaises(ValueError):
            reject_output_alias(CONFIGURATION, [CONFIGURATION])
        with tempfile.TemporaryDirectory() as directory:
            reject_output_alias(Path(directory) / "report.json", [CONFIGURATION])


if __name__ == "__main__":
    unittest.main()
