#!/usr/bin/env python3
"""Back up, restore, rebuild and reconcile a ResearchMAP Compose deployment (RM-091).

PostgreSQL and document storage are authoritative; pgvector rows and the Neo4j graph
are projections rebuilt from them. Every command acts on one named Compose project:

    python tools/recovery.py --project researchmap backup backups/2026-10-03
    python tools/recovery.py --project researchmap-recovery restore backups/2026-10-03
    python tools/recovery.py --project researchmap-recovery rebuild-projections
    python tools/recovery.py --project researchmap-recovery reconcile

Restore writes only to an empty target unless ``--replace --confirm <project>`` names
it. In production, restore and rebuild also need their authorization token, and they
are refused under CI. ``--evidence`` appends each command's record to a JSON-lines file;
``report`` renders that file as Markdown. See docs/development/recovery.md.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import tarfile
import time
import traceback
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

ROOT = Path(__file__).resolve().parents[1]
TOOL_VERSION = "researchmap-recovery-v1"
MANIFEST_SCHEMA = "researchmap-backup-v1"
MANIFEST = "manifest.json"
DUMP = "postgres.dump"
DOCUMENTS = "documents.tar"
STORAGE_PATH = "/var/lib/researchmap/documents"
# Every service that writes authoritative state. Similarity workers (RM-106) update reports,
# matches, their work queue and audit records, so they stop too: a commit between the
# table digests and the dump would make the manifest disagree with its own dump.
WRITERS = ("frontend", "api", "worker", "similarity-worker")

# Rebuildable projections: excluded from the authoritative comparison around a rebuild.
DERIVED_TABLES = frozenset(
    {
        "research_search_documents",
        "research_search_states",
        "document_chunk_embeddings",
        "proposal_text_embeddings",
        "graph_projection_states",
    }
)
# A rebuild appends these audit records and nothing else; every other record must stay.
AUDIT_TABLE = "audit_records"
REBUILD_AUDIT_ACTIONS = (
    "research_search.projections_cleared",
    "research_search.projection_rebuilt",
    "knowledge_graph.projection_rebuilt",
)

PRODUCTION_RESTORE_AUTHORIZATION = "RM-091-PRODUCTION-RESTORE"
# The same token the RM-051 graph rebuild already requires.
PRODUCTION_REBUILD_AUTHORIZATION = "RM-051-PRODUCTION-DERIVED-REBUILD"

_SESSION = "SET TimeZone TO 'UTC'; SET extra_float_digits TO 3; "
_ROW_DIGEST = "md5(coalesce(string_agg(md5(x::text), '' ORDER BY md5(x::text)), ''))"
TABLE_FACTS_SQL = (
    _SESSION + "SELECT coalesce(json_object_agg(t.table_name, json_build_object("
    "'rows', (xpath('/row/c/text()', query_to_xml(format("
    "'SELECT count(*) AS c FROM public.%I', t.table_name), false, true, '')))[1]::text::bigint, "
    "'digest', (xpath('/row/d/text()', query_to_xml(format("
    "'SELECT md5(coalesce(string_agg(md5(x::text), '''' ORDER BY md5(x::text)), '''')) AS d "
    "FROM public.%I x', t.table_name), false, true, '')))[1]::text"
    ") ORDER BY t.table_name), '{}'::json) "
    "FROM information_schema.tables t "
    "WHERE t.table_schema = 'public' AND t.table_type = 'BASE TABLE'"
)
AUDIT_DIGEST_SQL = (
    _SESSION
    + f"SELECT {_ROW_DIGEST} FROM public.{AUDIT_TABLE} x WHERE x.action NOT IN ("
    + ", ".join(f"'{action}'" for action in REBUILD_AUDIT_ACTIONS)
    + ")"
)
TABLE_COUNT_SQL = (
    "SELECT count(*) FROM information_schema.tables "
    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
)
HEAD_SQL = "SELECT string_agg(version_num, ',' ORDER BY version_num) FROM alembic_version"
VERSION_FILES_SQL = "SELECT storage_id || ' ' || sha256 FROM submission_versions ORDER BY id"


class RecoveryError(Exception):
    def __init__(
        self, code: str, message: str, details: Sequence[str] = (), output: str = ""
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = tuple(details)
        self.output = output


# Guards


def authorize(
    command: str,
    environment: str,
    authorization: str | None,
    environ: Mapping[str, str],
) -> None:
    """Restore and rebuild in production need their token, and never run under CI."""
    if environment != "production" or command not in {"restore", "rebuild-projections"}:
        return
    if environ.get("CI", "").strip().lower() not in {"", "0", "false"}:
        raise RecoveryError("refused_in_ci", f"Production {command} never runs under CI.")
    required = (
        PRODUCTION_RESTORE_AUTHORIZATION
        if command == "restore"
        else PRODUCTION_REBUILD_AUTHORIZATION
    )
    if authorization != required:
        raise RecoveryError(
            "production_authorization_required",
            f"Production {command} needs its separate authorization token.",
        )


def confirm_replace(project: str, *, empty: bool, replace: bool, confirm: str | None) -> None:
    """A target that holds data is replaced only when the operator names it."""
    if empty:
        return
    if not replace:
        raise RecoveryError(
            "target_not_empty",
            f"Project {project!r} already holds data. Restore into an empty project, or "
            f"pass --replace --confirm {project} to discard it.",
        )
    if confirm != project:
        raise RecoveryError(
            "confirmation_mismatch",
            f"--confirm must name the target project exactly ({project!r}).",
        )


# Pure checks


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def archive_files(path: Path) -> dict[str, dict[str, Any]]:
    """Size and SHA-256 of every regular file in a storage archive, by relative path."""
    files: dict[str, dict[str, Any]] = {}
    with tarfile.open(path, "r:") as archive:
        for member in archive:
            if not member.isfile():
                continue
            handle = archive.extractfile(member)
            assert handle is not None
            digest = hashlib.sha256()
            while block := handle.read(1024 * 1024):
                digest.update(block)
            name = member.name.removeprefix("./")
            files[name] = {"bytes": member.size, "sha256": digest.hexdigest()}
    return dict(sorted(files.items()))


def check_version_files(
    versions: Iterable[tuple[str, str]], files: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    """Every SubmissionVersion's file is stored, clean or quarantined, with its checksum."""
    problems: list[str] = []
    for storage_id, sha256 in versions:
        stored = [
            files[name]
            for name in (
                f"submissions/clean/{storage_id[:2]}/{storage_id}",
                f"submissions/quarantine/{storage_id[:2]}/{storage_id}",
            )
            if name in files
        ]
        if not stored:
            problems.append(f"version file {storage_id} is missing")
        elif all(item["sha256"] != sha256 for item in stored):
            problems.append(f"version file {storage_id} does not match its recorded SHA-256")
    return problems


def compare_tables(
    expected: Mapping[str, Mapping[str, Any]],
    actual: Mapping[str, Mapping[str, Any]],
    *,
    ignore: Iterable[str] = (),
) -> list[str]:
    """Every table present on both sides with the same row count and content digest."""
    skipped = set(ignore)
    problems: list[str] = []
    for name in sorted((set(expected) | set(actual)) - skipped):
        if name not in actual:
            problems.append(f"table {name} is missing")
        elif name not in expected:
            problems.append(f"table {name} is unexpected")
        elif expected[name]["rows"] != actual[name]["rows"]:
            problems.append(
                f"table {name} has {actual[name]['rows']} rows, expected {expected[name]['rows']}"
            )
        elif expected[name]["digest"] != actual[name]["digest"]:
            problems.append(f"table {name} content differs")
    return problems


def compare_files(
    expected: Mapping[str, Mapping[str, Any]], actual: Mapping[str, Mapping[str, Any]]
) -> list[str]:
    problems = [f"file {name} is missing" for name in sorted(set(expected) - set(actual))]
    problems += [f"file {name} is unexpected" for name in sorted(set(actual) - set(expected))]
    problems += [
        f"file {name} differs"
        for name in sorted(set(expected) & set(actual))
        if expected[name]["sha256"] != actual[name]["sha256"]
    ]
    return problems


def _is_digest(value: object, length: int) -> bool:
    return isinstance(value, str) and len(value) == length


def _is_count(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _records(value: object) -> dict[str, dict[str, Any]] | None:
    """A JSON object whose every value is an object, or None."""
    if not isinstance(value, dict):
        return None
    items = cast(dict[object, object], value)
    if not all(isinstance(key, str) and isinstance(item, dict) for key, item in items.items()):
        return None
    return cast(dict[str, dict[str, Any]], value)


def _all_have(records: dict[str, dict[str, Any]], count: str, digest: str, length: int) -> bool:
    return all(
        _is_count(item.get(count)) and _is_digest(item.get(digest), length)
        for item in records.values()
    )


def manifest_problems(manifest: Mapping[str, Any]) -> list[str]:
    """Everything restore relies on is present and well-formed."""
    problems: list[str] = []
    artifacts = _records(manifest.get("artifacts"))
    if artifacts is None or set(artifacts) != {DUMP, DOCUMENTS}:
        problems.append(f"artifacts must be exactly {DUMP} and {DOCUMENTS}")
    elif not _all_have(artifacts, "bytes", "sha256", 64):
        problems.append("an artifact lacks its size or SHA-256")
    if not isinstance(manifest.get("migration_head"), str) or not manifest["migration_head"]:
        problems.append("the migration head is missing")
    tables = _records(manifest.get("tables"))
    if not tables:
        problems.append("table counts and digests are missing")
    elif not _all_have(tables, "rows", "digest", 32):
        problems.append("a table lacks its row count or digest")
    for key in ("audit_digest", "authoritative_digest"):
        if not isinstance(manifest.get(key), str) or not manifest[key]:
            problems.append(f"{key} is missing")
    files = _records(manifest.get("files"))
    if files is None:
        problems.append("the stored-file list is missing")
    elif not _all_have(files, "bytes", "sha256", 64):
        problems.append("a stored file lacks its size or SHA-256")
    if not _is_count(manifest.get("version_files")):
        problems.append("the version-file count is missing")
    return problems


def verify_artifacts(backup: Path, manifest: Mapping[str, Any]) -> None:
    """The backup set is usable, complete and unmodified before anything reads it."""
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise RecoveryError("unsupported_backup", "The backup manifest schema is not supported.")
    if manifest.get("verified") is not True:
        raise RecoveryError(
            "backup_unusable",
            "This backup set was not verified when it was taken and cannot be restored.",
            [str(item) for item in cast(list[object], manifest.get("problems") or [])],
        )
    shape = manifest_problems(manifest)
    if shape:
        raise RecoveryError("backup_corrupt", "The backup manifest is incomplete.", shape)
    problems: list[str] = []
    for name, expected in manifest["artifacts"].items():
        path = backup / name
        if not path.is_file():
            problems.append(f"{name} is missing")
        elif path.stat().st_size != expected["bytes"] or sha256_file(path) != expected["sha256"]:
            problems.append(f"{name} does not match the manifest")
    if problems:
        raise RecoveryError("backup_corrupt", "The backup set failed verification.", problems)


def authoritative_changes(before: Mapping[str, Any], after: Mapping[str, Any]) -> list[str]:
    """Differences outside the projections and the rebuild's own audit records."""
    problems = compare_tables(
        before["tables"], after["tables"], ignore=DERIVED_TABLES | {AUDIT_TABLE}
    )
    if before["audit_digest"] != after["audit_digest"]:
        problems.append("audit records other than the rebuild's own changed")
    return problems


def authoritative_digest(facts: Mapping[str, Any]) -> str:
    """One digest of every authoritative table, comparable across rebuilds."""
    tables = {
        name: value["digest"]
        for name, value in facts["tables"].items()
        if name not in DERIVED_TABLES and name != AUDIT_TABLE
    }
    payload = json.dumps(
        {"tables": tables, "audit": facts["audit_digest"]}, sort_keys=True
    ).encode()
    return hashlib.sha256(payload).hexdigest()


# Compose access


Runner = Callable[..., "subprocess.CompletedProcess[bytes]"]


def read_env_file(path: Path | None) -> dict[str, str]:
    values: dict[str, str] = {}
    if path is None or not path.is_file():
        return values
    for line in path.read_text("utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            values[key.strip()] = value.strip().strip("'\"")
    return values


@dataclass
class Compose:
    project: str
    env_file: Path | None
    # One file, or several applied in order like `docker compose -f a -f b`, so a server
    # override (infrastructure/azure/compose.server.yaml) stays in force.
    compose_file: Path | tuple[Path, ...]
    environ: Mapping[str, str] = field(default_factory=lambda: dict(os.environ))
    runner: Runner = subprocess.run

    def setting(self, name: str, default: str) -> str:
        # Compose gives the shell environment precedence over the env file.
        return self.environ.get(name) or read_env_file(self.env_file).get(name) or default

    @property
    def environment(self) -> str:
        return self.setting("RESEARCHMAP_ENV", "development")

    @property
    def database(self) -> str:
        return self.setting("POSTGRES_DB", "researchmap")

    @property
    def user(self) -> str:
        return self.setting("POSTGRES_USER", "researchmap")

    def command(self, *args: str) -> list[str]:
        files = self.compose_file if isinstance(self.compose_file, tuple) else (self.compose_file,)
        base = ["docker", "compose", "-p", self.project]
        for path in files:
            base += ["-f", str(path)]
        if self.env_file is not None:
            base += ["--env-file", str(self.env_file)]
        return [*base, *args]

    def run(self, *args: str, stdin: Path | None = None, stdout: Path | None = None) -> str:
        command = self.command(*args)
        with (
            stdin.open("rb") if stdin else open(os.devnull, "rb") as source,
            stdout.open("wb") if stdout else _NullContext() as target,
        ):
            completed = self.runner(
                command,
                stdin=source,
                stdout=target if stdout else subprocess.PIPE,
                stderr=subprocess.PIPE,
                check=False,
            )
        if completed.returncode != 0:
            error = (completed.stderr or b"").decode("utf-8", "replace").strip()
            output = (completed.stdout or b"").decode("utf-8", "replace").strip()
            raise RecoveryError(
                "command_failed",
                f"{' '.join(args[:3])} exited with {completed.returncode}",
                [line for line in (output[-4000:], error[-4000:]) if line],
                output=output,
            )
        return (completed.stdout or b"").decode("utf-8", "replace")

    def sql(self, statement: str, database: str | None = None) -> str:
        return self.run(
            "exec",
            "-T",
            "postgres",
            "psql",
            "-U",
            self.user,
            "-d",
            database or self.database,
            "-v",
            "ON_ERROR_STOP=1",
            "-qtAX",
            "-c",
            statement,
        ).strip()

    def running(self) -> list[str]:
        output = self.run("ps", "--status", "running", "--services")
        return [line.strip() for line in output.splitlines() if line.strip()]

    def tool(self, service: str, *args: str) -> dict[str, Any]:
        """Run a backend operator command in a one-off container; parse its JSON line."""
        try:
            output = self.run("run", "--rm", "--no-deps", "-T", service, *args)
        except RecoveryError as error:
            payload = _last_json(error.output)
            if payload is not None:
                return payload
            raise
        payload = _last_json(output)
        if payload is None:
            raise RecoveryError("unexpected_output", f"{args[2]} printed no JSON result.")
        return payload

    def storage(self, *args: str, stdin: Path | None = None, stdout: Path | None = None) -> str:
        return self.run(
            "run",
            "--rm",
            "--no-deps",
            "-T",
            "--entrypoint",
            args[0],
            "api",
            *args[1:],
            stdin=stdin,
            stdout=stdout,
        )


class _NullContext:
    def __enter__(self) -> None:
        return None

    def __exit__(self, *_: object) -> None:
        return None


def _last_json(output: str) -> dict[str, Any] | None:
    """The last JSON object printed, on one line or pretty-printed over several."""
    lines = output.splitlines()
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].lstrip().startswith("{"):
            try:
                value = json.loads("\n".join(lines[index:]))
            except json.JSONDecodeError:
                continue
            if isinstance(value, dict):
                return value
    return None


# Facts


def database_facts(compose: Compose) -> dict[str, Any]:
    return {
        "migration_head": compose.sql(HEAD_SQL),
        "tables": json.loads(compose.sql(TABLE_FACTS_SQL)),
        "audit_digest": compose.sql(AUDIT_DIGEST_SQL),
    }


def version_files(compose: Compose) -> list[tuple[str, str]]:
    pairs = []
    for line in compose.sql(VERSION_FILES_SQL).splitlines():
        if line.strip():
            storage_id, sha256 = line.split()
            pairs.append((storage_id, sha256))
    return pairs


def archive_storage(compose: Compose, target: Path) -> None:
    compose.storage("tar", "-C", STORAGE_PATH, "-cf", "-", ".", stdout=target)


def tool_versions(compose: Compose) -> dict[str, str]:
    return {
        "recovery_tool": TOOL_VERSION,
        "pg_dump": compose.run("exec", "-T", "postgres", "pg_dump", "--version").strip(),
        "docker_compose": compose.runner(
            ["docker", "compose", "version", "--short"], capture_output=True, check=False
        )
        .stdout.decode()
        .strip(),
    }


@dataclass
class Steps:
    timings: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])

    def run(self, name: str, action: Callable[[], Any]) -> Any:
        started = time.monotonic()
        try:
            return action()
        finally:
            self.timings.append(
                {"name": name, "duration_seconds": round(time.monotonic() - started, 2)}
            )


class _Quiesced:
    """Stop the services that write, and start again the ones that were running."""

    def __init__(self, compose: Compose, steps: Steps, *, restart: bool = True) -> None:
        self.compose = compose
        self.steps = steps
        self.restart = restart
        self.stopped: list[str] = []

    def __enter__(self) -> _Quiesced:
        running = self.compose.running()
        self.stopped = [name for name in WRITERS if name in running]
        if self.stopped:
            self.steps.run("stop writers", lambda: self.compose.run("stop", *self.stopped))
        return self

    def __exit__(self, *_: object) -> None:
        if self.restart and self.stopped:
            self.steps.run(
                "restart writers",
                lambda: self.compose.run("up", "-d", "--wait", *self.stopped),
            )


# Commands


def backup(compose: Compose, target: Path, steps: Steps) -> dict[str, Any]:
    if target.exists() and any(target.iterdir()):
        raise RecoveryError(
            "backup_exists", f"{target} is not empty; backups are never overwritten."
        )
    target.mkdir(parents=True, exist_ok=True)
    dump = target / DUMP
    documents = target / DOCUMENTS
    with _Quiesced(compose, steps):
        facts = steps.run("read database facts", lambda: database_facts(compose))
        steps.run(
            "dump PostgreSQL",
            lambda: compose.run(
                "exec",
                "-T",
                "postgres",
                "pg_dump",
                "-U",
                compose.user,
                "-d",
                compose.database,
                "--format=custom",
                "--no-owner",
                "--no-privileges",
                stdout=dump,
            ),
        )
        steps.run("archive document storage", lambda: archive_storage(compose, documents))
        versions = steps.run("read version files", lambda: version_files(compose))
    files = steps.run("hash stored files", lambda: archive_files(documents))
    problems = check_version_files(versions, files)
    manifest = {
        "schema": MANIFEST_SCHEMA,
        "created_at": _now(),
        "source": {"project": compose.project, "environment": compose.environment},
        "tools": tool_versions(compose),
        "migration_head": facts["migration_head"],
        "tables": facts["tables"],
        "audit_digest": facts["audit_digest"],
        "authoritative_digest": authoritative_digest(facts),
        "artifacts": {
            path.name: {"bytes": path.stat().st_size, "sha256": sha256_file(path)}
            for path in (dump, documents)
        },
        "files": files,
        "version_files": len(versions),
        # Restore refuses a set that is not verified, before it touches any target.
        "verified": not problems,
        "problems": problems,
    }
    (target / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", "utf-8")
    if problems:
        raise RecoveryError(
            "source_inconsistent",
            "The source's files do not match its records. The set is kept for diagnosis "
            "and marked unusable: restore refuses it.",
            problems,
        )
    return _summary(manifest)


def _summary(manifest: Mapping[str, Any]) -> dict[str, Any]:
    tables = manifest["tables"]
    return {
        "migration_head": manifest["migration_head"],
        "tables": len(tables),
        "rows": sum(item["rows"] for item in tables.values()),
        "authoritative_digest": manifest["authoritative_digest"],
        "files": len(manifest["files"]),
        "version_files": manifest["version_files"],
        "artifacts": manifest["artifacts"],
    }


def load_manifest(backup: Path) -> dict[str, Any]:
    path = backup / MANIFEST
    if not path.is_file():
        raise RecoveryError("backup_corrupt", f"{path} is missing.")
    try:
        manifest = json.loads(path.read_text("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RecoveryError("backup_corrupt", f"{path} is not valid JSON.") from error
    if not isinstance(manifest, dict):
        raise RecoveryError("backup_corrupt", f"{path} is not a manifest.")
    return manifest


def restore(
    compose: Compose,
    backup_dir: Path,
    steps: Steps,
    *,
    replace: bool,
    confirm: str | None,
    scratch: Path,
) -> dict[str, Any]:
    manifest = load_manifest(backup_dir)
    steps.run("verify backup set", lambda: verify_artifacts(backup_dir, manifest))
    steps.run(
        "start PostgreSQL and Neo4j", lambda: compose.run("up", "-d", "--wait", "postgres", "neo4j")
    )

    def guard() -> bool:
        tables = int(compose.sql(TABLE_COUNT_SQL))
        stored = compose.storage("find", STORAGE_PATH, "-mindepth", "1", "-print", "-quit")
        empty = tables == 0 and not stored.strip()
        confirm_replace(compose.project, empty=empty, replace=replace, confirm=confirm)
        return empty

    # Refuse before taking a running application offline...
    guard()
    running = [name for name in WRITERS if name in compose.running()]
    if running:
        steps.run("stop writers", lambda: compose.run("stop", *running))
    # ...and check again once nothing writes; a refusal then brings it back.
    try:
        empty = guard()
    except RecoveryError:
        if running:
            steps.run("restart writers", lambda: compose.run("up", "-d", "--wait", *running))
        raise
    if not empty:
        database = compose.database.replace('"', '""')

        def clear() -> None:
            compose.sql(f'DROP DATABASE IF EXISTS "{database}" WITH (FORCE)', "postgres")
            compose.sql(f'CREATE DATABASE "{database}" OWNER "{compose.user}"', "postgres")
            compose.storage("find", STORAGE_PATH, "-mindepth", "1", "-delete")

        steps.run("discard confirmed target", clear)
    steps.run(
        "restore PostgreSQL",
        lambda: compose.run(
            "exec",
            "-T",
            "postgres",
            "pg_restore",
            "-U",
            compose.user,
            "-d",
            compose.database,
            "--exit-on-error",
            "--single-transaction",
            "--no-owner",
            "--no-privileges",
            stdin=backup_dir / DUMP,
        ),
    )
    steps.run(
        "restore document storage",
        lambda: compose.storage(
            "tar",
            "-C",
            STORAGE_PATH,
            "-xf",
            "-",
            "--no-same-owner",
            stdin=backup_dir / DOCUMENTS,
        ),
    )
    return steps.run("verify restored data", lambda: verify_restored(compose, manifest, scratch))


def verify_restored(compose: Compose, manifest: Mapping[str, Any], scratch: Path) -> dict[str, Any]:
    facts = database_facts(compose)
    problems: list[str] = []
    if facts["migration_head"] != manifest["migration_head"]:
        problems.append(
            f"migration head is {facts['migration_head']}, expected {manifest['migration_head']}"
        )
    problems += compare_tables(manifest["tables"], facts["tables"])
    if facts["audit_digest"] != manifest["audit_digest"]:
        problems.append("audit records differ")
    scratch.mkdir(parents=True, exist_ok=True)
    archive = scratch / "restored-documents.tar"
    archive_storage(compose, archive)
    try:
        files = archive_files(archive)
    finally:
        archive.unlink(missing_ok=True)
    problems += compare_files(manifest["files"], files)
    versions = version_files(compose)
    problems += check_version_files(versions, files)
    if problems:
        raise RecoveryError(
            "restore_unverified", "The restored data does not match the backup.", problems
        )
    return {
        "migration_head": facts["migration_head"],
        "tables_verified": len(facts["tables"]),
        "rows_verified": sum(item["rows"] for item in facts["tables"].values()),
        "files_verified": len(files),
        "version_files_verified": len(versions),
        "authoritative_digest": authoritative_digest(facts),
    }


def rebuild_projections(
    compose: Compose, steps: Steps, *, resume: bool, authorization: str | None
) -> dict[str, Any]:
    token = ["--production-authorization", authorization] if authorization else []
    steps.run(
        "start PostgreSQL and Neo4j", lambda: compose.run("up", "-d", "--wait", "postgres", "neo4j")
    )
    with _Quiesced(compose, steps):
        before = steps.run("read authoritative facts", lambda: database_facts(compose))
        search_args = ["--confirm-derived-rebuild", *token, *(["--resume"] if resume else [])]
        search = steps.run(
            "rebuild search projections",
            lambda: compose.tool(
                "worker",
                "python",
                "-m",
                "app.research_knowledge.search_cli",
                "rebuild",
                *search_args,
            ),
        )
        if search.get("status") != "rebuilt":
            raise RecoveryError(
                "search_rebuild_failed", "The search rebuild did not finish.", [json.dumps(search)]
            )
        graph = steps.run(
            "rebuild graph projection",
            lambda: compose.tool(
                "worker",
                "python",
                "-m",
                "app.research_knowledge.graph_cli",
                "rebuild",
                "--confirm-derived-rebuild",
                *token,
            ),
        )
        if graph.get("status") != "rebuilt":
            raise RecoveryError(
                "graph_rebuild_failed", "The graph rebuild did not finish.", [json.dumps(graph)]
            )
        after = steps.run("read authoritative facts again", lambda: database_facts(compose))
        changes = authoritative_changes(before, after)
        if changes:
            raise RecoveryError(
                "authoritative_changed", "The rebuild changed authoritative data.", changes
            )
        result = steps.run("reconcile", lambda: _reconcile(compose))
    return {
        "search": search,
        "graph": graph,
        "authoritative_digest_before": authoritative_digest(before),
        "authoritative_digest_after": authoritative_digest(after),
        "projection_rows": {
            name: after["tables"][name]["rows"]
            for name in sorted(DERIVED_TABLES)
            if name in after["tables"]
        },
        "reconcile": result,
    }


def _reconcile(compose: Compose) -> dict[str, Any]:
    search = compose.tool("api", "python", "-m", "app.research_knowledge.search_cli", "reconcile")
    graph = compose.tool("api", "python", "-m", "app.research_knowledge.graph_cli", "reconcile")
    storage = compose.tool("api", "python", "-m", "app.documents_submissions.reconcile")
    problems: list[str] = []
    if search.get("status") != "in_sync":
        problems.append("search projections diverge from PostgreSQL")
    if graph.get("status") != "in_sync":
        problems.append("the graph diverges from PostgreSQL")
    if storage.get("unreferenced") or storage.get("stale_incoming"):
        problems.append("document storage holds files no record references")
    result = {"search": search, "graph": graph, "storage": storage}
    if problems:
        raise RecoveryError(
            "diverged",
            "Reconciliation found unexplained divergence.",
            [*problems, json.dumps(result)],
        )
    return result


def reconcile(compose: Compose, steps: Steps) -> dict[str, Any]:
    steps.run(
        "start PostgreSQL and Neo4j", lambda: compose.run("up", "-d", "--wait", "postgres", "neo4j")
    )
    facts = steps.run("read authoritative facts", lambda: database_facts(compose))
    result = steps.run("reconcile", lambda: _reconcile(compose))
    return {"authoritative_digest": authoritative_digest(facts), **result}


# Evidence


def environment_facts() -> dict[str, str]:
    def version(*command: str) -> str:
        try:
            completed = subprocess.run(command, capture_output=True, check=False, timeout=30)
        except (OSError, subprocess.TimeoutExpired):
            return "unavailable"
        return completed.stdout.decode("utf-8", "replace").strip() or "unavailable"

    commit = version("git", "-C", str(ROOT), "rev-parse", "--short", "HEAD")
    if version("git", "-C", str(ROOT), "status", "--porcelain") != "unavailable":
        commit += " (with uncommitted changes)"
    return {
        "host": f"{platform.system()} {platform.release()} ({platform.machine()})",
        "python": platform.python_version(),
        "docker": version("docker", "version", "--format", "{{.Server.Version}}"),
        "docker_compose": version("docker", "compose", "version", "--short"),
        "commit": commit,
    }


def append_evidence(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(record, sort_keys=True) + "\n")


def render_report(records: Sequence[Mapping[str, Any]], title: str) -> str:
    lines = [f"# {title}", ""]
    if records:
        environment = records[0].get("environment", {})
        lines += ["## Environment", ""]
        lines += [f"- **{key}:** {value}" for key, value in sorted(environment.items())]
        lines.append("")
    lines += [
        "## Commands",
        "",
        "| # | Command | Project | Outcome | Duration (s) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for number, record in enumerate(records, start=1):
        lines.append(
            f"| {number} | `{record['command_line']}` | {record['project']} | "
            f"{record['outcome']} | {record['duration_seconds']} |"
        )
    for number, record in enumerate(records, start=1):
        lines += ["", f"## {number}. {record['command']} ({record['outcome']})", ""]
        lines.append(f"Started {record['started_at']}, took {record['duration_seconds']} s.")
        lines += ["", "| Step | Duration (s) |", "| --- | --- |"]
        lines += [f"| {step['name']} | {step['duration_seconds']} |" for step in record["steps"]]
        lines += [
            "",
            "```json",
            json.dumps(record.get("result") or record.get("error"), indent=2, sort_keys=True),
            "```",
        ]
    return "\n".join(lines) + "\n"


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


# Entry point


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--project", default="researchmap", help="the Compose project to act on")
    parser.add_argument("--env-file", type=Path, help="the Compose env file of that project")
    parser.add_argument(
        "--compose-file",
        type=Path,
        action="append",
        help="a Compose file; repeat it to add overrides in order (default: compose.yaml)",
    )
    parser.add_argument("--evidence", type=Path, help="append this command's record (JSON lines)")
    commands = parser.add_subparsers(dest="command", required=True)
    backup_parser = commands.add_parser(
        "backup", help="dump PostgreSQL and archive document storage"
    )
    backup_parser.add_argument("target", type=Path)
    restore_parser = commands.add_parser("restore", help="restore and verify a backup set")
    restore_parser.add_argument("backup", type=Path)
    restore_parser.add_argument("--replace", action="store_true")
    restore_parser.add_argument("--confirm")
    restore_parser.add_argument("--production-authorization")
    restore_parser.add_argument(
        "--scratch", type=Path, help="where to stage the verification archive"
    )
    rebuild_parser = commands.add_parser(
        "rebuild-projections", help="rebuild pgvector rows and the graph"
    )
    rebuild_parser.add_argument("--resume", action="store_true")
    rebuild_parser.add_argument("--production-authorization")
    commands.add_parser("reconcile", help="compare projections and storage with PostgreSQL")
    report_parser = commands.add_parser("report", help="render an evidence file as Markdown")
    report_parser.add_argument("evidence_file", type=Path)
    report_parser.add_argument("output", type=Path)
    report_parser.add_argument("--title", default="Recovery drill evidence")
    return parser


def main(argv: Sequence[str] | None = None, compose: Compose | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "report":
        records = [
            json.loads(line)
            for line in args.evidence_file.read_text("utf-8").splitlines()
            if line.strip()
        ]
        args.output.write_text(render_report(records, args.title), "utf-8")
        print(json.dumps({"status": "rendered", "commands": len(records)}))
        return 0
    files = tuple(args.compose_file or [ROOT / "compose.yaml"])
    compose = compose or Compose(args.project, args.env_file, files)
    steps = Steps()
    started = time.monotonic()
    started_at = _now()
    outcome = "succeeded"
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    try:
        authorize(
            args.command,
            compose.environment,
            getattr(args, "production_authorization", None),
            compose.environ,
        )
        if args.command == "backup":
            result = backup(compose, args.target, steps)
        elif args.command == "restore":
            result = restore(
                compose,
                args.backup,
                steps,
                replace=args.replace,
                confirm=args.confirm,
                scratch=args.scratch or args.backup.parent / f".{compose.project}-verify",
            )
        elif args.command == "rebuild-projections":
            result = rebuild_projections(
                compose, steps, resume=args.resume, authorization=args.production_authorization
            )
        else:
            result = reconcile(compose, steps)
    except RecoveryError as failure:
        outcome = "failed"
        error = {"code": failure.code, "message": failure.message, "details": list(failure.details)}
    except Exception as failure:  # recorded as evidence, then reported in full
        outcome = "failed"
        error = {"code": "unexpected_error", "message": repr(failure), "details": []}
        traceback.print_exc()
    record = {
        "command": args.command,
        "command_line": "python tools/recovery.py "
        + " ".join(argv if argv is not None else sys.argv[1:]),
        "project": compose.project,
        "environment_name": compose.environment,
        "started_at": started_at,
        "duration_seconds": round(time.monotonic() - started, 2),
        "outcome": outcome,
        "steps": steps.timings,
        "result": result,
        "error": error,
    }
    if args.evidence is not None:
        append_evidence(args.evidence, {**record, "environment": environment_facts()})
    print(
        json.dumps({"status": outcome, "result": result, "error": error}, indent=2, sort_keys=True)
    )
    return 0 if outcome == "succeeded" else 1


if __name__ == "__main__":
    raise SystemExit(main())
