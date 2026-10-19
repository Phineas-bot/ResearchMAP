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
DOCS = recovery.DOCUMENTS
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


def complete_manifest(directory: Path, **overrides: Any) -> dict[str, Any]:
    """A verified manifest for the artifacts in ``directory``."""
    manifest: dict[str, Any] = {
        "schema": recovery.MANIFEST_SCHEMA,
        "verified": True,
        "problems": [],
        "migration_head": "20261018_0027",
        "tables": {"research_works": {"rows": 2, "digest": "a" * 32}},
        "audit_digest": "b" * 32,
        "authoritative_digest": "c" * 64,
        "files": {f"submissions/clean/ab/{STORAGE_ID}": {"bytes": len(CONTENT), "sha256": SHA}},
        "version_files": 1,
        "artifacts": {
            name: {
                "bytes": (directory / name).stat().st_size,
                "sha256": recovery.sha256_file(directory / name),
            }
            for name in (recovery.DUMP, recovery.DOCUMENTS)
            if (directory / name).is_file()
        },
    }
    manifest.update(overrides)
    return manifest


Answer = str | bytes | list[str]


class Recorder:
    """Stands in for ``subprocess.run``: records commands, answers from a script.

    The first key found in a command answers it; a list answers successive calls.
    """

    def __init__(self, answers: dict[str, Answer] | None = None) -> None:
        self.commands: list[list[str]] = []
        self.answers = answers or {}

    def __call__(self, command: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.commands.append(command)
        joined = " ".join(command)
        output = b""
        for key, value in self.answers.items():
            if key in joined:
                if isinstance(value, list):
                    value = value.pop(0) if len(value) > 1 else value[0]
                output = value if isinstance(value, bytes) else value.encode()
                break
        target = kwargs.get("stdout")
        if hasattr(target, "write"):
            target.write(output)
            output = b""
        return subprocess.CompletedProcess(command, 0, output, b"")

    def ran(self, fragment: str) -> bool:
        return any(fragment in " ".join(command) for command in self.commands)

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
    def test_override_files_are_passed_in_order(self) -> None:
        server = Compose(
            "researchmap",
            Path("server.env"),
            (Path("compose.yaml"), Path("infrastructure/azure/compose.server.yaml")),
        )
        self.assertEqual(
            server.command("up", "-d"),
            [
                "docker",
                "compose",
                "-p",
                "researchmap",
                "-f",
                "compose.yaml",
                "-f",
                str(Path("infrastructure/azure/compose.server.yaml")),
                "--env-file",
                "server.env",
                "up",
                "-d",
            ],
        )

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
        manifest = complete_manifest(
            self.directory,
            artifacts={
                recovery.DUMP: {"bytes": 4, "sha256": hashlib.sha256(b"dump").hexdigest()},
                recovery.DOCUMENTS: {"bytes": 1, "sha256": "0" * 64},
            },
        )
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

    def test_an_incomplete_manifest_is_refused(self) -> None:
        (self.directory / recovery.DUMP).write_bytes(b"dump")
        storage_archive(self.directory / recovery.DOCUMENTS, {})
        self.assertEqual(recovery.manifest_problems(complete_manifest(self.directory)), [])

        without_documents = complete_manifest(self.directory)
        del without_documents["artifacts"][recovery.DOCUMENTS]
        without_tables = complete_manifest(self.directory, tables={})
        unhashed_file = complete_manifest(self.directory, files={"submissions/x": {"bytes": 1}})
        for manifest, problem in (
            (without_documents, f"artifacts must be exactly {recovery.DUMP} and {DOCS}"),
            (without_tables, "table counts and digests are missing"),
            (unhashed_file, "a stored file lacks its size or SHA-256"),
        ):
            with self.subTest(problem=problem), self.assertRaises(RecoveryError) as refused:
                verify_artifacts(self.directory, manifest)
            self.assertEqual(refused.exception.code, "backup_corrupt")
            self.assertIn(problem, refused.exception.details)

    def test_a_backup_marked_unverified_is_refused(self) -> None:
        (self.directory / recovery.DUMP).write_bytes(b"dump")
        storage_archive(self.directory / recovery.DOCUMENTS, {})
        manifest = complete_manifest(
            self.directory, verified=False, problems=[f"version file {STORAGE_ID} is missing"]
        )

        with self.assertRaises(RecoveryError) as refused:
            verify_artifacts(self.directory, manifest)

        self.assertEqual(refused.exception.code, "backup_unusable")
        self.assertEqual(refused.exception.details, (f"version file {STORAGE_ID} is missing",))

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
        self.backup = backup
        self.write_manifest(complete_manifest(backup))

    def write_manifest(self, manifest: dict[str, Any]) -> None:
        (self.backup / recovery.MANIFEST).write_text(json.dumps(manifest), "utf-8")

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

    def test_an_incomplete_manifest_never_reaches_a_confirmed_replacement(self) -> None:
        manifest = complete_manifest(self.backup)
        del manifest["artifacts"][recovery.DOCUMENTS]
        self.write_manifest(manifest)
        recorder = Recorder({"information_schema.tables": "87"})

        code = self.run_restore(recorder, "--replace", "--confirm", "researchmap-recovery")

        self.assertEqual(code, 1)
        self.assertEqual(recorder.commands, [])

    def test_a_live_target_refused_by_the_guard_stays_online(self) -> None:
        recorder = Recorder({"information_schema.tables": "87", "--status running": "api\nworker"})

        self.assertEqual(self.run_restore(recorder), 1)
        self.assertFalse(recorder.ran(" stop "))
        self.assertEqual(recorder.mutations(), [])

    def test_writers_restart_when_the_target_fills_while_they_stop(self) -> None:
        recorder = Recorder(
            {"information_schema.tables": ["0", "4"], "--status running": "api\nworker"}
        )

        self.assertEqual(self.run_restore(recorder), 1)
        self.assertTrue(recorder.ran("stop api worker"))
        self.assertTrue(recorder.ran("up -d --wait api worker"))
        self.assertEqual(recorder.mutations(), [])


class BackupTests(unittest.TestCase):
    def test_a_backup_of_an_inconsistent_source_is_marked_unusable(self) -> None:
        directory = Path(tempfile.mkdtemp())
        documents = io.BytesIO()
        with tarfile.open(fileobj=documents, mode="w"):
            pass
        recorder = Recorder(
            {
                "json_object_agg": json.dumps({"research_works": {"rows": 1, "digest": "a" * 32}}),
                "FROM alembic_version": "20261018_0027",
                "public.audit_records": "b" * 32,
                "storage_id ||": f"{STORAGE_ID} {SHA}",
                "pg_dump -U": b"dump",
                "-cf -": documents.getvalue(),
            }
        )
        target = directory / "backup"

        with unittest.mock.patch("sys.stdout", io.StringIO()):
            code = recovery.main(["backup", str(target)], compose(recorder))

        self.assertEqual(code, 1)
        manifest = json.loads((target / recovery.MANIFEST).read_text("utf-8"))
        self.assertIs(manifest["verified"], False)
        self.assertEqual(manifest["problems"], [f"version file {STORAGE_ID} is missing"])
        with self.assertRaises(RecoveryError) as refused:
            verify_artifacts(target, manifest)
        self.assertEqual(refused.exception.code, "backup_unusable")

    def test_a_backup_stops_every_writer_including_the_similarity_workers(self) -> None:
        documents = io.BytesIO()
        with tarfile.open(fileobj=documents, mode="w"):
            pass
        recorder = Recorder(
            {
                "--status running": "frontend\napi\nworker\nsimilarity-worker\npostgres",
                "json_object_agg": json.dumps({"research_works": {"rows": 0, "digest": "a" * 32}}),
                "FROM alembic_version": "20261029_0038",
                "public.audit_records": "b" * 32,
                "pg_dump -U": b"dump",
                "-cf -": documents.getvalue(),
            }
        )
        target = Path(tempfile.mkdtemp()) / "backup"

        with unittest.mock.patch("sys.stdout", io.StringIO()):
            recovery.main(["backup", str(target)], compose(recorder))

        # Similarity jobs write reports, matches and audit records: a commit between the
        # table digests and the dump would make the backup disagree with its manifest.
        commands = [" ".join(command) for command in recorder.commands]
        stop = "stop frontend api worker similarity-worker"
        self.assertTrue(any(stop in command for command in commands))
        stopped = next(index for index, command in enumerate(commands) if stop in command)
        dumped = next(index for index, command in enumerate(commands) if "pg_dump -U" in command)
        self.assertLess(stopped, dumped)
        self.assertTrue(recorder.ran("up -d --wait frontend api worker similarity-worker"))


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
