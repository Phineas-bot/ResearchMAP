from __future__ import annotations

import ast
import json
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from app.identity.policy import ROLE_DEFINITIONS  # noqa: E402

MATRIX = Path(__file__).with_name("authorization-matrix.json")
REVIEW = Path(__file__).with_name("release-review.json")
FINDINGS = Path(__file__).with_name("findings.json")
PUBLIC_ROLE = "public"
RESULTS = {"allow", "deny", "hidden"}
LEAKAGE_SURFACES = {
    "api",
    "ui",
    "files",
    "logs",
    "search",
    "counts",
    "notifications",
    "graph",
    "public_projection",
}
REVIEW_AREAS = {
    "authorization",
    "uploads_inputs",
    "provider_egress",
    "containers",
    "dependencies",
}


def load_json(path: Path) -> dict[str, Any]:
    with path.open(encoding="utf-8") as stream:
        value = json.load(stream)
    if not isinstance(value, dict):
        raise AssertionError(f"{path} must contain a JSON object")
    return value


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
            if isinstance(item, ast.ClassDef):
                for method in item.body:
                    if isinstance(method, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                        method.name.startswith("test_")
                    ):
                        discovered.add(f"{relative}::{item.name}::{method.name}")
    return discovered


class AuthorizationMatrixContractTests(unittest.TestCase):
    def test_matrix_covers_every_role_action_cell_and_matches_policy(self) -> None:
        matrix = load_json(MATRIX)
        roles = [PUBLIC_ROLE, *ROLE_DEFINITIONS]
        self.assertEqual(matrix["roles"], roles)
        actions = matrix["actions"]
        self.assertGreaterEqual(len(actions), 15)
        self.assertEqual(len({item["id"] for item in actions}), len(actions))

        for item in actions:
            with self.subTest(action=item["id"]):
                expectations = item["expectations"]
                self.assertEqual(set(expectations), set(roles))
                required = item.get("required_capability")
                explicit = set(item.get("allowed_roles", []))
                self.assertFalse(required and explicit)
                for role, cell in expectations.items():
                    self.assertIn(cell["result"], RESULTS)
                    self.assertTrue(cell["evidence"])
                    if required:
                        allowed = role != PUBLIC_ROLE and any(
                            capability.value == required
                            for capability in ROLE_DEFINITIONS[role].capabilities
                        )
                    else:
                        allowed = role in explicit
                    self.assertEqual(
                        cell["result"] == "allow",
                        allowed,
                        f"{role}/{item['id']} contradicts the canonical role policy",
                    )

    def test_every_matrix_cell_and_action_references_executable_evidence(self) -> None:
        matrix = load_json(MATRIX)
        available = python_tests()
        for item in matrix["actions"]:
            for evidence in item["enforcement_evidence"]:
                self.assertIn(evidence, available, f"missing enforcement evidence: {evidence}")
            for role, cell in item["expectations"].items():
                self.assertIn(
                    cell["evidence"], available, f"missing cell evidence: {role}/{item['id']}"
                )

    def test_every_restricted_data_surface_has_negative_evidence(self) -> None:
        review = load_json(REVIEW)
        surfaces = review["restricted_data_surfaces"]
        self.assertEqual(set(surfaces), LEAKAGE_SURFACES)
        available = python_tests()
        for surface, evidence in surfaces.items():
            with self.subTest(surface=surface):
                self.assertGreaterEqual(len(evidence), 1)
                for node_id in evidence:
                    self.assertIn(node_id, available)

    def test_security_review_areas_have_reproducible_evidence(self) -> None:
        review = load_json(REVIEW)
        areas = review["security_review"]
        self.assertEqual(set(areas), REVIEW_AREAS)
        for area, evidence in areas.items():
            with self.subTest(area=area):
                self.assertGreaterEqual(len(evidence), 1)
                for relative in evidence:
                    self.assertTrue((ROOT / relative).is_file(), relative)

    def test_container_defaults_enforce_the_reviewed_runtime_boundaries(self) -> None:
        compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")
        backend_dockerfile = (ROOT / "backend" / "Dockerfile").read_text(encoding="utf-8")
        frontend_dockerfile = (ROOT / "frontend" / "Dockerfile").read_text(encoding="utf-8")

        self.assertNotIn("privileged: true", compose)
        self.assertNotIn("network_mode: host", compose)
        self.assertIn("network_mode: none", compose)
        self.assertGreaterEqual(compose.count("no-new-privileges:true"), 5)
        self.assertGreaterEqual(compose.count("cap_drop: [ALL]"), 4)
        self.assertGreaterEqual(compose.count("read_only: true"), 3)
        self.assertGreaterEqual(backend_dockerfile.count("USER researchmap"), 3)
        self.assertIn("nginxinc/nginx-unprivileged", frontend_dockerfile)
        self.assertTrue((ROOT / "backend" / "uv.lock").is_file())
        self.assertTrue((ROOT / "frontend" / "pnpm-lock.yaml").is_file())

    def test_no_unresolved_critical_or_high_finding_is_marked_releasable(self) -> None:
        findings = load_json(FINDINGS)
        for finding in findings["findings"]:
            with self.subTest(finding=finding["id"]):
                self.assertIn(finding["severity"], {"critical", "high", "medium", "low"})
                self.assertIn(finding["status"], {"resolved", "accepted", "open"})
                if finding["status"] == "accepted":
                    self.assertTrue(finding.get("accepted_by"))
                    self.assertTrue(finding.get("acceptance_reference"))
                self.assertFalse(
                    finding["severity"] in {"critical", "high"}
                    and finding["status"] != "resolved",
                    f"release-blocking finding: {finding['id']}",
                )


if __name__ == "__main__":
    unittest.main()
