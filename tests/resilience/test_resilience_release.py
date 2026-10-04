from __future__ import annotations

import ast
import json
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCENARIOS = Path(__file__).with_name("scenarios.json")


def python_tests() -> set[str]:
    discovered: set[str] = set()
    for path in ROOT.rglob("test_*.py"):
        if any(part in {".git", ".venv", "node_modules"} for part in path.parts):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        relative = path.relative_to(ROOT).as_posix()
        for item in tree.body:
            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and item.name.startswith(
                "test_"
            ):
                discovered.add(f"{relative}::{item.name}")
    return discovered


class ResilienceReleaseTests(unittest.TestCase):
    def test_live_outages_have_bounded_detection_core_and_recovery_contracts(self) -> None:
        configuration = json.loads(SCENARIOS.read_text(encoding="utf-8"))
        self.assertEqual(configuration["outage_detection_seconds_max"], 10)
        self.assertEqual(configuration["core_request_ms_max"], 2000)
        self.assertEqual(configuration["recovery_seconds_max"], 60)
        self.assertEqual(
            {scenario["id"] for scenario in configuration["live_scenarios"]},
            {"graph_projection_unavailable", "document_processing_unavailable"},
        )
        for scenario in configuration["live_scenarios"]:
            self.assertGreaterEqual(len(scenario["services"]), 1)
            self.assertEqual(
                set(scenario["core_targets"]), {"health", "workspace", "search", "public"}
            )

    def test_provider_outages_reference_executable_failure_path_tests(self) -> None:
        configuration = json.loads(SCENARIOS.read_text(encoding="utf-8"))
        self.assertEqual(
            {scenario["id"] for scenario in configuration["adapter_scenarios"]},
            {
                "ai_provider_timeout_and_circuit_breaker",
                "github_provider_failure",
                "scanner_and_parser_failure",
            },
        )
        available = python_tests()
        for scenario in configuration["adapter_scenarios"]:
            for node_id in scenario["evidence"]:
                self.assertIn(node_id, available)

    def test_outage_probe_always_restarts_stopped_services(self) -> None:
        source = Path(__file__).with_name("compose_outages.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        finalizers = [node for node in ast.walk(tree) if isinstance(node, ast.Try) and node.finalbody]
        self.assertTrue(finalizers, "controlled outages need a cleanup finalizer")
        self.assertIn('compose("start", services)', source)


if __name__ == "__main__":
    unittest.main()
