from __future__ import annotations

import importlib.util
import tomllib
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("researchmap_harness", ROOT / "tools" / "researchmap.py")
assert SPEC and SPEC.loader
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)


VALID_BODY = """### Task ID

RM-PROPOSAL-001

### Goal

Show a researcher the current status of an owned proposal.

### User value

Researchers can follow proposal progress without contacting an administrator.

### Modules

- research-lifecycle
- backend
- frontend

### Write scope

- backend/app/research_lifecycle/**
- frontend/src/features/proposals/**

### Scope

- Read-only status API
- Proposal status component

### Non-goals

- Proposal approval
- Email delivery

### Acceptance criteria

- Given an owned proposal, when its page loads, then its status is shown.
- Given another researcher's proposal, when status is requested, then protected data is not returned.

### Risk

High

### Additional verification

- task-specific backend tests
- task-specific frontend tests

### Dependencies

- RM-IDENTITY-001

### Additional context

- docs/api/api-contract.md

### Open decisions

_No response_
"""


class IssueContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = harness.load_toml(ROOT / "harness" / "manifest.toml")
        cls.context_map = harness.load_toml(ROOT / "harness" / "context-map.toml")

    def test_complete_issue_generates_valid_deterministic_task_toml(self) -> None:
        event = {
            "issue": {
                "number": 42,
                "title": "[Feature] View proposal status",
                "html_url": "https://github.com/Phineas-bot/ResearchMAP/issues/42",
                "body": VALID_BODY,
                "labels": [{"name": "type:feature"}],
            }
        }

        task, errors = harness.task_from_issue_event(event, self.manifest, self.context_map, ROOT)
        rendered_once = harness.render_task_toml(task)
        rendered_twice = harness.render_task_toml(task)
        decoded = tomllib.loads(rendered_once)

        self.assertEqual([], errors)
        self.assertEqual(rendered_once, rendered_twice)
        self.assertEqual("RM-PROPOSAL-001", decoded["id"])
        self.assertEqual("feature", decoded["type"])
        self.assertEqual(
            ["before_implementation", "before_merge"],
            decoded["human_gates"],
        )
        self.assertEqual(
            [],
            harness.validate_task_data(decoded, self.manifest, self.context_map, ROOT),
        )

    def test_incomplete_issue_returns_actionable_errors(self) -> None:
        event = {
            "issue": {
                "number": 43,
                "title": "Unstructured request",
                "html_url": "https://github.com/Phineas-bot/ResearchMAP/issues/43",
                "body": "Please build the whole proposal system.",
                "labels": [],
            }
        }

        task, errors = harness.task_from_issue_event(event, self.manifest, self.context_map, ROOT)
        feedback = harness.render_issue_feedback(task, errors)

        self.assertTrue(any("supported type label" in error for error in errors))
        self.assertTrue(any("missing issue-form section: Task ID" in error for error in errors))
        self.assertIn("needs input", feedback.lower())
        self.assertNotIn("```toml", feedback)

    def test_duplicate_issue_sections_are_rejected(self) -> None:
        sections, errors = harness.parse_issue_form_body(
            "### Task ID\n\nRM-ONE\n\n### Task ID\n\nRM-TWO"
        )

        self.assertEqual("RM-ONE", sections["Task ID"])
        self.assertIn("duplicate issue-form section: Task ID", errors)

    def test_all_issue_forms_expose_the_shared_contract_sections(self) -> None:
        self.assertEqual([], harness.validate_issue_forms(ROOT))

    def test_generated_feedback_escapes_untrusted_issue_markup(self) -> None:
        event = {
            "issue": {
                "number": 44,
                "title": "[Feature] Safe feedback",
                "html_url": "https://github.com/Phineas-bot/ResearchMAP/issues/44",
                "body": VALID_BODY.replace(
                    "Show a researcher the current status of an owned proposal.",
                    "Show status </code><script>unsafe()</script> safely.",
                ),
                "labels": [{"name": "type:feature"}],
            }
        }

        task, errors = harness.task_from_issue_event(event, self.manifest, self.context_map, ROOT)
        feedback = harness.render_issue_feedback(task, errors)

        self.assertEqual([], errors)
        self.assertNotIn("<script>", feedback)
        self.assertIn("&lt;script&gt;", feedback)

    def test_issue_workflow_uses_compatible_comment_pagination(self) -> None:
        workflow = (ROOT / ".github" / "workflows" / "issue-contract.yml").read_text(
            encoding="utf-8"
        )

        self.assertNotIn("--paginate --slurp", workflow)
        self.assertIn('comment_ids="$(gh api --paginate "$comments_endpoint"', workflow)
        self.assertIn("comment_id=\"${comment_ids%%$'\\n'*}\"", workflow)


if __name__ == "__main__":
    unittest.main()
