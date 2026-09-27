from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("project_harness", ROOT / "tools" / "harness.py")
assert SPEC and SPEC.loader
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)


class HarnessTests(unittest.TestCase):
    def test_checked_in_harness_and_repository_are_valid(self) -> None:
        self.assertEqual([], harness.validate_harness(ROOT))
        self.assertEqual([], harness.validate_repository(ROOT))

    def test_low_and_medium_risk_proceed_without_plan_approval(self) -> None:
        self.assertFalse(harness.risk_gates("low")["plan_approval"])
        self.assertFalse(harness.risk_gates("medium")["plan_approval"])
        self.assertTrue(harness.risk_gates("medium")["review_before_merge"])

    def test_high_and_critical_work_keep_meaningful_gates(self) -> None:
        self.assertTrue(harness.risk_gates("high")["plan_approval"])
        self.assertFalse(harness.risk_gates("high")["execution_approval"])
        self.assertTrue(harness.risk_gates("critical")["execution_approval"])

    def test_repository_escape_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "escapes the repository"):
            harness.repository_path("../outside.md", ROOT)

    def test_project_rules_are_configuration_driven(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "harness").mkdir()
            (root / "harness" / "project.toml").write_text(
                """version = 1
name = "Portable example"
minimum_python = "3.11"
verification_command = "python tools/harness.py verify"
instructions = ["AGENTS.md"]

[repository]
required_paths = ["missing.txt"]
""",
                encoding="utf-8",
            )

            errors = harness.validate_repository(root)

        self.assertIn("repository is missing required path: missing.txt", errors)

    def test_project_configuration_keeps_the_portable_core_small(self) -> None:
        project = harness.load_toml(ROOT / "harness" / "project.toml")
        required = project["repository"]["required_paths"]

        self.assertIn("AGENTS.md", required)
        self.assertIn("tools/harness.py", required)
        self.assertIn("harness/project.toml", required)

    def test_design_system_is_required_and_linked(self) -> None:
        project = harness.load_toml(ROOT / "harness" / "project.toml")
        required = project["repository"]["required_paths"]
        linked = {
            rule["glob"]
            for rule in project["repository"]["rules"]
            if rule.get("contains") == "docs/design/ui-system.md"
        }

        self.assertIn("docs/design/ui-system.md", required)
        self.assertIn(".agents/skills/build-ui-screen/SKILL.md", required)
        self.assertEqual(linked, {"AGENTS.md", "frontend/AGENTS.md"})

    def test_engineering_contract_artifacts_are_required(self) -> None:
        project = harness.load_toml(ROOT / "harness" / "project.toml")
        required = project["repository"]["required_paths"]

        self.assertIn("backend/alembic.ini", required)
        self.assertIn("backend/uv.lock", required)
        self.assertIn("frontend/pnpm-lock.yaml", required)
        self.assertIn(".github/workflows/backend.yml", required)
        self.assertIn(".github/workflows/frontend.yml", required)
        self.assertIn(".github/workflows/integration.yml", required)


if __name__ == "__main__":
    unittest.main()
