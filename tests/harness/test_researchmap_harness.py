from __future__ import annotations

import importlib.util
import unittest
from copy import deepcopy
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("researchmap_harness", ROOT / "tools" / "researchmap.py")
assert SPEC and SPEC.loader
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)


class HarnessContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = harness.load_toml(ROOT / "harness" / "manifest.toml")
        cls.context_map = harness.load_toml(ROOT / "harness" / "context-map.toml")
        cls.task = harness.load_toml(ROOT / "harness" / "examples" / "task.toml")
        cls.state = harness.load_toml(ROOT / "harness" / "examples" / "state.toml")

    def test_checked_in_harness_is_valid(self) -> None:
        self.assertEqual([], harness.validate_harness(ROOT))

    def test_context_route_is_minimal_ordered_and_unique(self) -> None:
        route = harness.resolve_context(self.task, self.manifest, self.context_map)
        paths = [item["path"] for item in route]

        self.assertEqual(paths, list(dict.fromkeys(paths)))
        self.assertEqual("AGENTS.md", paths[0])
        self.assertIn("docs/data/research-work-lifecycle.md", paths)
        self.assertIn("docs/testing/test-strategy.md", paths)
        self.assertNotIn("docs/intelligence/ai-gateway.md", paths)

    def test_high_risk_task_requires_plan_approval(self) -> None:
        task = deepcopy(self.task)
        task["risk"] = "high"
        task["human_gates"] = ["before_merge"]

        errors = harness.validate_task_data(task, self.manifest, self.context_map, ROOT)

        self.assertIn("high-risk tasks require the before_implementation human gate", errors)

    def test_unknown_skill_is_rejected(self) -> None:
        task = deepcopy(self.task)
        task["skills"].append("invented-procedure")

        errors = harness.validate_task_data(task, self.manifest, self.context_map, ROOT)

        self.assertTrue(any("unknown canonical skill" in error for error in errors))

    def test_repository_escape_is_rejected(self) -> None:
        task = deepcopy(self.task)
        task["context"]["required"] = ["../outside.md"]

        errors = harness.validate_task_data(task, self.manifest, self.context_map, ROOT)

        self.assertTrue(any("escapes the repository" in error for error in errors))

    def test_ready_state_requires_completed_verification(self) -> None:
        state = deepcopy(self.state)
        state["status"] = "ready_for_review"

        errors = harness.validate_state_data(state)

        self.assertTrue(any("cannot contain failed or not_run checks" in error for error in errors))

    def test_completed_state_cannot_retain_human_decisions(self) -> None:
        state = deepcopy(self.state)
        state["status"] = "completed"
        state["checks"][0]["result"] = "passed"
        state["human_decisions_required"] = ["Approve the release."]

        errors = harness.validate_state_data(state)

        self.assertIn("completed state cannot contain unresolved human decisions", errors)


if __name__ == "__main__":
    unittest.main()
