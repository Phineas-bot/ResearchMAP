from __future__ import annotations

import json
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
MANIFEST = Path(__file__).with_name("journeys.json")
REQUIRED_JOURNEYS = {
    "sign_in",
    "workspace",
    "submission",
    "review",
    "discovery",
    "public_portal",
    "reference_data",
    "research_classification",
    "public_homepage",
    "agent_access",
}
REQUIRED_DIMENSIONS = {"semantics", "keyboard", "focus", "responsive"}


def load_manifest() -> dict[str, Any]:
    with MANIFEST.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise AssertionError("journeys.json must contain a JSON object")
    return value


class AccessibilityReleaseContractTests(unittest.TestCase):
    def test_key_journeys_have_semantic_keyboard_focus_and_responsive_evidence(self) -> None:
        manifest = load_manifest()
        self.assertEqual(manifest["standard"], "WCAG 2.2 AA")
        journeys = manifest["journeys"]
        self.assertEqual({journey["id"] for journey in journeys}, REQUIRED_JOURNEYS)
        axe_suite = (ROOT / "frontend/src/a11y.test.tsx").read_text(encoding="utf-8")

        for journey in journeys:
            with self.subTest(journey=journey["id"]):
                self.assertTrue((ROOT / journey["component"]).is_file())
                self.assertIn(journey["axe_case"], axe_suite)
                self.assertEqual(set(journey["evidence"]), REQUIRED_DIMENSIONS)
                for dimension, records in journey["evidence"].items():
                    self.assertGreaterEqual(len(records), 1, dimension)
                    for record in records:
                        path = ROOT / record["path"]
                        self.assertTrue(path.is_file(), record["path"])
                        self.assertIn(
                            record["contains"],
                            path.read_text(encoding="utf-8"),
                            f"{journey['id']}/{dimension}: {record['path']}",
                        )

    def test_global_accessibility_guards_are_present(self) -> None:
        base_css = (ROOT / "frontend/src/design/base.css").read_text(encoding="utf-8")
        shell = (ROOT / "frontend/src/app/AppShell.tsx").read_text(encoding="utf-8")
        axe_helper = (ROOT / "frontend/src/test/axe.ts").read_text(encoding="utf-8")

        self.assertIn(":focus-visible", base_css)
        self.assertIn("prefers-reduced-motion: reduce", base_css)
        self.assertIn("className=\"skip-link\"", shell)
        self.assertIn("<nav aria-label=\"Workspace\"", shell)
        self.assertIn("<main id=\"content\"", shell)
        self.assertIn('violation.impact === "serious"', axe_helper)
        self.assertIn('violation.impact === "critical"', axe_helper)


if __name__ == "__main__":
    unittest.main()
