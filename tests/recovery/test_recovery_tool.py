"""Guards, verification and evidence of the recovery tool (RM-091).

These run without Docker: Compose is replaced by a recorder. The disposable drill in
``recovery_drill.py`` exercises the same commands against a real stack.
"""

from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tarfile
import tempfile
import unittest
import unittest.mock
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))

import recovery  # noqa: E402
from recovery import (  # noqa: E402
    Compose,
    RecoveryError,
    archive_files,
    authoritative_changes,
    authoritative_digest,
    authorize,
    check_version_files,
    compare_files,
    compare_tables,
    confirm_replace,
    verify_artifacts,
)

STORAGE_ID = "ab" + "0" * 30
CONTENT = b"%PDF-1.7 exact submitted bytes"
SHA = hashlib.sha256(CONTENT).hexdigest()


def tables(**overrides: tuple[int, str]) -> dict[str, dict[str, Any]]:
    value = {
        "research_works": {"rows": 2, "digest": "w"},
        "submission_versions": {"rows": 3, "digest": "v"},
        "research_search_documents": {"rows": 3, "digest": "s"},
        "audit_records": {"rows": 9, "digest": "a"},
    }
    for name, (rows, digest) in overrides.items():
        value[name] = {"rows": rows, "digest": digest}
    return value


def storage_archive(path: Path, files: dict[str, bytes]) -> None:
    with tarfile.open(path, "w") as archive:
        directory = tarfile.TarInfo("./submissions")
        directory.type = tarfile.DIRTYPE
        archive.addfile(directory)
        for name, content in files.items():
            info = tarfile.TarInfo(f"./{name}")
            info.size = len(content)
            archive.addfile(info, io.BytesIO(content))


class Recorder:
    """Stands in for ``subprocess.run``: records commands, answers from a script."""

    def __init__(self, answers: dict[str, str] | None = None) -> None:
        self.commands: list[list[str]] = []
        self.answers = answers or {}

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.commands.append(command)
        joined = " ".join(command)
        output = next((value for key, value in self.answers.items() if key in joined), "")
        return subprocess.CompletedProcess(command, 0, output.encode(), b"")

    def mutations(self) -> list[str]:
        mutating = ("pg_restore", "DROP DATABASE", "-delete", "-xf")
        return [" ".join(c) for c in self.commands if any(m in " ".join(c) for m in mutating)]


def compose(recorder: Recorder, **environ: str) -> Compose:
    return Compose(
        "researchmap-recovery",
        None,
        Path("compose.yaml"),
        environ={"RESEARCHMAP_ENV": "development", **environ},
        runner=recorder,
    )


class GuardTests(unittest.TestCase):
    def test_development_needs_no_token(self) -> None:
        authorize("restore", "development", None, {})
        authorize("rebuild-projections", "development", None, {"CI": "true"})

    def test_production_restore_and_rebuild_need_their_own_token(self) -> None:
        for command in ("restore", "rebuild-projections"):
            with self.assertRaises(RecoveryError) as refused:
                authorize(command, "production", None, {})
            self.assertEqual(refused.exception.code, "production_authorization_required")
        with self.assertRaises(RecoveryError):
            authorize("restore", "production", recovery.PRODUCTION_REBUILD_AUTHORIZATION, {})
        authorize("restore", "production", recovery.PRODUCTION_RESTORE_AUTHORIZATION, {})
        authorize(
            "rebuild-projections", "production", recovery.PRODUCTION_REBUILD_AUTHORIZATION, {}
        )

    def test_production_recovery_is_refused_under_ci_even_with_the_token(self) -> None:
        with self.assertRaises(RecoveryError) as refused:
            authorize(
                "restore", "production", recovery.PRODUCTION_RESTORE_AUTHORIZATION, {"CI": "true"}
            )
        self.assertEqual(refused.exception.code, "refused_in_ci")

    def test_read_only_commands_are_never_gated(self) -> None:
        authorize("backup", "production", None, {"CI": "true"})
        authorize("reconcile", "production", None, {"CI": "true"})

    def test_a_target_with_data_is_replaced_only_when_named(self) -> None:
        confirm_replace("researchmap-recovery", empty=True, replace=False, confirm=None)
        with self.assertRaises(RecoveryError) as refused:
            confirm_replace("researchmap-recovery", empty=False, replace=False, confirm=None)
        self.assertEqual(refused.exception.code, "target_not_empty")
        with self.assertRaises(RecoveryError) as mismatch:
            confirm_replace(
                "researchmap-recovery", empty=False, replace=True, confirm="researchmap"
            )
        self.assertEqual(mismatch.exception.code, "confirmation_mismatch")
        confirm_replace(
            "researchmap-recovery", empty=False, replace=True, confirm="researchmap-recovery"
        )


class VerificationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())

    def test_archive_hashes_every_regular_file_by_relative_path(self) -> None:
        archive = self.directory / "documents.tar"
        name = f"submissions/clean/ab/{STORAGE_ID}"
        storage_archive(archive, {name: CONTENT})

        self.assertEqual(archive_files(archive), {name: {"bytes": len(CONTENT), "sha256": SHA}})

    def test_every_version_file_must_be_stored_with_its_checksum(self) -> None:
        clean = {f"submissions/clean/ab/{STORAGE_ID}": {"sha256": SHA}}
        quarantined = {f"submissions/quarantine/ab/{STORAGE_ID}": {"sha256": SHA}}

        self.assertEqual(check_version_files([(STORAGE_ID, SHA)], clean), [])
        self.assertEqual(check_version_files([(STORAGE_ID, SHA)], quarantined), [])
        self.assertEqual(
            check_version_files([(STORAGE_ID, SHA)], {}),
            [f"version file {STORAGE_ID} is missing"],
        )
        self.assertEqual(
            check_version_files([(STORAGE_ID, "f" * 64)], clean),
            [f"version file {STORAGE_ID} does not match its recorded SHA-256"],
        )

    def test_table_comparison_reports_counts_content_and_shape(self) -> None:
        self.assertEqual(compare_tables(tables(), tables()), [])
        actual = tables(research_works=(1, "w"), submission_versions=(3, "changed"))
        del actual["audit_records"]
        actual["unexpected"] = {"rows": 0, "digest": ""}

        self.assertEqual(
            compare_tables(tables(), actual),
            [
                "table audit_records is missing",
                "table research_works has 1 rows, expected 2",
                "table submission_versions content differs",
                "table unexpected is unexpected",
            ],
        )

    def test_file_comparison_reports_missing_extra_and_changed_files(self) -> None:
        expected = {"a": {"sha256": "1"}, "b": {"sha256": "2"}}
        actual = {"b": {"sha256": "3"}, "c": {"sha256": "4"}}

        self.assertEqual(
            compare_files(expected, actual),
            ["file a is missing", "file c is unexpected", "file b differs"],
        )

    def test_a_modified_backup_set_is_refused_before_it_is_read(self) -> None:
        dump = self.directory / recovery.DUMP
        dump.write_bytes(b"dump")
        manifest = {
            "schema": recovery.MANIFEST_SCHEMA,
            "artifacts": {
                recovery.DUMP: {"bytes": 4, "sha256": hashlib.sha256(b"dump").hexdigest()},
                recovery.DOCUMENTS: {"bytes": 1, "sha256": "0" * 64},
            },
        }
        with self.assertRaises(RecoveryError) as missing:
            verify_artifacts(self.directory, manifest)
        self.assertEqual(missing.exception.details, (f"{recovery.DOCUMENTS} is missing",))

        dump.write_bytes(b"DUMP")
        (self.directory / recovery.DOCUMENTS).write_bytes(b"x")
        manifest["artifacts"][recovery.DOCUMENTS]["sha256"] = hashlib.sha256(b"x").hexdigest()
        with self.assertRaises(RecoveryError) as modified:
            verify_artifacts(self.directory, manifest)
        self.assertEqual(modified.exception.code, "backup_corrupt")
        self.assertEqual(
            modified.exception.details, (f"{recovery.DUMP} does not match the manifest",)
        )

    def test_rebuild_may_change_only_projections_and_its_own_audit_records(self) -> None:
        before = {"tables": tables(), "audit_digest": "kept"}
        rebuilt = {
            "tables": tables(research_search_documents=(5, "new"), audit_records=(14, "more")),
            "audit_digest": "kept",
        }
        self.assertEqual(authoritative_changes(before, rebuilt), [])
        self.assertEqual(authoritative_digest(before), authoritative_digest(rebuilt))

        changed = {
            "tables": tables(research_works=(2, "edited")),
            "audit_digest": "rewritten",
        }
        self.assertEqual(
            authoritative_changes(before, changed),
            [
                "table research_works content differs",
                "audit records other than the rebuild's own changed",
            ],
        )
        self.assertNotEqual(authoritative_digest(before), authoritative_digest(changed))


class RestoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.directory = Path(tempfile.mkdtemp())
        backup = self.directory / "backup"
        backup.mkdir()
        (backup / recovery.DUMP).write_bytes(b"dump")
        storage_archive(backup / recovery.DOCUMENTS, {})
        manifest = {
            "schema": recovery.MANIFEST_SCHEMA,
            "artifacts": {
                name: {
                    "bytes": (backup / name).stat().st_size,
                    "sha256": recovery.sha256_file(backup / name),
                }
                for name in (recovery.DUMP, recovery.DOCUMENTS)
            },
        }
        (backup / recovery.MANIFEST).write_text(json.dumps(manifest), "utf-8")
        self.backup = backup

    def run_restore(self, recorder: Recorder, *args: str, **environ: str) -> int:
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            return recovery.main(
                ["restore", str(self.backup), "--scratch", str(self.directory / "scratch"), *args],
                compose(recorder, **environ),
            )

    def test_a_non_empty_target_is_left_untouched_without_confirmation(self) -> None:
        recorder = Recorder({"information_schema.tables": "87"})

        self.assertEqual(self.run_restore(recorder), 1)
        self.assertEqual(recorder.mutations(), [])

    def test_a_wrong_confirmation_is_left_untouched(self) -> None:
        recorder = Recorder({"information_schema.tables": "87"})

        self.assertEqual(self.run_restore(recorder, "--replace", "--confirm", "researchmap"), 1)
        self.assertEqual(recorder.mutations(), [])

    def test_production_restore_without_its_token_touches_nothing(self) -> None:
        recorder = Recorder()

        self.assertEqual(self.run_restore(recorder, RESEARCHMAP_ENV="production"), 1)
        self.assertEqual(recorder.commands, [])

    def test_a_corrupt_backup_is_refused_before_the_target_is_touched(self) -> None:
        (self.backup / recovery.DUMP).write_bytes(b"tampered")
        recorder = Recorder()

        self.assertEqual(self.run_restore(recorder), 1)
        self.assertEqual(recorder.commands, [])


class EvidenceTests(unittest.TestCase):
    def test_failed_commands_are_recorded_with_their_reason(self) -> None:
        directory = Path(tempfile.mkdtemp())
        evidence = directory / "evidence.jsonl"
        recorder = Recorder({"information_schema.tables": "3"})
        backup = directory / "missing-backup"

        with unittest.mock.patch("sys.stdout", io.StringIO()):
            code = recovery.main(
                ["--evidence", str(evidence), "restore", str(backup)], compose(recorder)
            )

        self.assertEqual(code, 1)
        [record] = [json.loads(line) for line in evidence.read_text("utf-8").splitlines()]
        self.assertEqual(record["outcome"], "failed")
        self.assertEqual(record["error"]["code"], "backup_corrupt")
        self.assertIn("python", record["environment"])

        report = directory / "evidence.md"
        with unittest.mock.patch("sys.stdout", io.StringIO()):
            recovery.main(["report", str(evidence), str(report)])
        rendered = report.read_text("utf-8")
        self.assertIn("| 1 | `python tools/recovery.py --evidence", rendered)
        self.assertIn("backup_corrupt", rendered)

    def test_backend_results_are_read_from_one_line_or_pretty_json(self) -> None:
        self.assertEqual(recovery._last_json('log\n{"status": "in_sync"}\n'), {"status": "in_sync"})
        pretty = '{"message": "log"}\n' + json.dumps(
            {"unreferenced": 0, "items": [{"a": 1}]}, indent=2
        )
        self.assertEqual(recovery._last_json(pretty), {"unreferenced": 0, "items": [{"a": 1}]})
        self.assertIsNone(recovery._last_json("no result"))


if __name__ == "__main__":
    unittest.main()
