from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("researchmap_harness", ROOT / "tools" / "researchmap.py")
assert SPEC and SPEC.loader
harness = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(harness)


BOUNDARIES = {
    "version": 1,
    "backend_root": "backend/app",
    "package_prefixes": ["app", "backend.app"],
    "modules": ["identity", "research_lifecycle"],
    "public_surfaces": ["contracts", "events", "public"],
}


class ImportBoundaryTests(unittest.TestCase):
    def test_cross_module_internal_import_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "backend" / "app" / "research_lifecycle" / "service.py"
            source.parent.mkdir(parents=True)
            source.write_text(
                "from app.identity.persistence.models import User\n",
                encoding="utf-8",
            )

            errors = harness.validate_import_boundaries(root, BOUNDARIES)

        self.assertEqual(1, len(errors))
        self.assertIn("research_lifecycle cannot import identity.persistence", errors[0])

    def test_explicit_public_contract_and_same_module_imports_are_allowed(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "backend" / "app" / "research_lifecycle" / "service.py"
            source.parent.mkdir(parents=True)
            source.write_text(
                "from app.identity.contracts import CurrentUser\n"
                "from app.research_lifecycle.persistence import ProposalRepository\n",
                encoding="utf-8",
            )

            errors = harness.validate_import_boundaries(root, BOUNDARIES)

        self.assertEqual([], errors)

    def test_relative_cross_module_internal_import_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "backend" / "app" / "research_lifecycle" / "application" / "service.py"
            source.parent.mkdir(parents=True)
            source.write_text(
                "from ...identity.domain import User\n",
                encoding="utf-8",
            )

            errors = harness.validate_import_boundaries(root, BOUNDARIES)

        self.assertEqual(1, len(errors))
        self.assertIn("research_lifecycle cannot import identity.domain", errors[0])

    def test_relative_module_alias_cannot_bypass_the_boundary(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "backend" / "app" / "research_lifecycle" / "service.py"
            source.parent.mkdir(parents=True)
            source.write_text("from .. import identity\n", encoding="utf-8")

            errors = harness.validate_import_boundaries(root, BOUNDARIES)

        self.assertEqual(1, len(errors))
        self.assertIn("research_lifecycle cannot import identity", errors[0])

    def test_syntax_error_is_reported_as_boundary_validation_failure(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "backend" / "app" / "identity" / "broken.py"
            source.parent.mkdir(parents=True)
            source.write_text("from app.identity import (\n", encoding="utf-8")

            errors = harness.validate_import_boundaries(root, BOUNDARIES)

        self.assertEqual(1, len(errors))
        self.assertIn("cannot parse Python for import-boundary validation", errors[0])


if __name__ == "__main__":
    unittest.main()
