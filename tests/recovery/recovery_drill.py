#!/usr/bin/env python3
"""Run the RM-091 recovery drill on disposable Compose projects.

    python tests/recovery/recovery_drill.py --env-file <recovery.env> --workdir <scratch dir>

The drill never touches a project whose name does not start with
``researchmap-recovery``. It:

1. builds both projects' images, starts the source project, migrates it and seeds it
   through the API;
2. waits until search and graph projections are current, then reconciles the source;
3. backs the source up and stops it;
4. restores the backup into a second, empty project and verifies it, and shows that a
   second restore into that now non-empty project is refused;
5. rebuilds every projection there (the restored Neo4j starts empty), proving the
   authoritative digest unchanged, then resumes the rebuild to show it is idempotent;
6. starts the restored stack and requires the same search answer and the same
   downloaded bytes over HTTP as the source gave before backup;
7. reconciles, renders the evidence report, and removes both disposable projects.

The env file must give the stack host ports that do not collide with a development
stack; the two projects run one at a time, so they share them.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RECOVERY = [sys.executable, str(ROOT / "tools" / "recovery.py")]
PREFIX = "researchmap-recovery"


class DrillFailure(Exception):
    pass


class Project:
    def __init__(self, name: str, env_file: Path) -> None:
        if not name.startswith(PREFIX):
            raise DrillFailure(f"{name!r} is not a disposable recovery project")
        self.name = name
        self.env_file = env_file

    def compose(self, *args: str, stdin: Path | None = None, check: bool = True) -> str:
        command = [
            "docker",
            "compose",
            "-p",
            self.name,
            "--env-file",
            str(self.env_file),
            "-f",
            str(ROOT / "compose.yaml"),
            *args,
        ]
        with stdin.open("rb") if stdin else open(os.devnull, "rb") as source:
            completed = subprocess.run(command, stdin=source, capture_output=True, check=False)
        output = completed.stdout.decode("utf-8", "replace")
        if check and completed.returncode != 0:
            raise DrillFailure(
                f"{' '.join(args[:4])} exited {completed.returncode}:\n{output[-3000:]}\n"
                + completed.stderr.decode("utf-8", "replace")[-3000:]
            )
        return output

    def recovery(self, evidence: Path, *args: str) -> tuple[int, dict[str, Any]]:
        command = [
            *RECOVERY,
            "--project",
            self.name,
            "--env-file",
            str(self.env_file),
            "--evidence",
            str(evidence),
            *args,
        ]
        completed = subprocess.run(command, capture_output=True, check=False, cwd=ROOT)
        try:
            result = json.loads(completed.stdout.decode("utf-8"))
        except json.JSONDecodeError as error:
            raise DrillFailure(
                f"recovery {args[0]} printed no result:\n"
                + completed.stderr.decode("utf-8", "replace")[-4000:]
            ) from error
        return completed.returncode, result

    def json_line(self, *args: str) -> dict[str, Any]:
        output = self.compose(*args, check=False)
        for line in reversed(output.splitlines()):
            if line.strip().startswith("{"):
                return json.loads(line)
        return {}


def log(message: str) -> None:
    print(f"[drill {datetime.now(UTC):%H:%M:%S}] {message}", flush=True)


def wait_for_projections(project: Project, *, timeout: float = 900) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        search = project.json_line(
            "exec", "-T", "api", "python", "-m", "app.research_knowledge.search_cli", "reconcile"
        )
        graph = project.json_line(
            "exec", "-T", "api", "python", "-m", "app.research_knowledge.graph_cli", "status"
        )
        if (
            search.get("status") == "in_sync"
            and search.get("expected", 0) >= 2
            and graph.get("works", 0) >= 2
            and graph.get("lagged") == 0
        ):
            return {"search": search, "graph": graph}
        time.sleep(5)
    raise DrillFailure("projections did not become current in time")


PENDING_JOBS = """
import json, os
from sqlalchemy import create_engine, text
with create_engine(os.environ["DATABASE_URL"]).connect() as connection:
    pending = connection.execute(
        text("SELECT count(*) FROM background_jobs WHERE status IN ('queued', 'running')")
    ).scalar_one()
print(json.dumps({"pending_jobs": pending}))
"""


def wait_for_background_work(project: Project, *, timeout: float = 1800) -> dict[str, Any]:
    """Wait until no background job is queued or running. Read-only."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = project.json_line("exec", "-T", "api", "python", "-c", PENDING_JOBS)
        if result.get("pending_jobs") == 0:
            return result
        time.sleep(10)
    raise DrillFailure("background jobs were still pending when the drill gave up")


def check_service(project: Project, seeded: dict[str, Any]) -> dict[str, Any]:
    """Search and download through the API, as a researcher would."""
    output = project.compose(
        "exec",
        "-T",
        "-e",
        f"VERSION_ID={seeded['submitted']['submission_version_id']}",
        "api",
        "python",
        "-",
        stdin=ROOT / "tests/recovery/check_service.py",
    )
    result = json.loads(output.strip().splitlines()[-1])
    if result["download_sha256"] != seeded["submitted"]["sha256"]:
        raise DrillFailure(f"{project.name} serves different bytes from the uploaded file")
    return result


def run(args: argparse.Namespace, facts: dict[str, Any]) -> None:
    source = Project(args.source_project, args.env_file)
    target = Project(args.target_project, args.env_file)
    workdir: Path = args.workdir
    workdir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    evidence = workdir / f"evidence-{stamp}.jsonl"
    backup = workdir / f"backup-{stamp}"
    timings: dict[str, float] = {}
    facts["timings_seconds"] = timings
    facts["evidence_file"] = str(evidence)

    def step(name: str, action: Any) -> Any:
        log(name)
        started = time.monotonic()
        value = action()
        timings[name] = round(time.monotonic() - started, 1)
        return value

    for project in (source, target):
        if project.compose("ps", "-a", "-q").strip():
            raise DrillFailure(f"{project.name} already has containers; remove it first")

    for project in (source, target):
        step(f"build {project.name} images", lambda project=project: project.compose("build"))
    step("start source stack", lambda: source.compose("up", "-d", "--wait"))
    step(
        "migrate source", lambda: source.compose("exec", "-T", "api", "alembic", "upgrade", "head")
    )
    step(
        "seed demo users",
        lambda: source.compose(
            "exec", "-T", "api", "python", "-m", "app.identity.cli", "seed-demo"
        ),
    )
    seeded = step(
        "seed research data through the API",
        lambda: json.loads(
            source.compose(
                "exec", "-T", "api", "python", "-", stdin=ROOT / "tests/recovery/seed_drill_data.py"
            )
            .strip()
            .splitlines()[-1]
        ),
    )
    facts["seeded"] = seeded
    facts["source_projections"] = step("wait for projections", lambda: wait_for_projections(source))
    facts["source_http"] = step(
        "search and download on source", lambda: check_service(source, seeded)
    )
    # The baseline must be taken on a quiet source. Background jobs, such as a similarity
    # evaluation waiting for its paraphrase pieces (RM-106), would otherwise commit
    # between the reconcile and the backup and change the authoritative digest.
    facts["source_background_work"] = step(
        "wait for background work", lambda: wait_for_background_work(source)
    )

    def expect(code_result: tuple[int, dict[str, Any]], *, succeeds: bool = True) -> dict[str, Any]:
        code, result = code_result
        if (code == 0) != succeeds:
            raise DrillFailure(json.dumps(result, indent=2))
        return result

    facts["source_reconcile"] = step(
        "reconcile source", lambda: expect(source.recovery(evidence, "reconcile"))
    )
    facts["backup"] = step(
        "back up source", lambda: expect(source.recovery(evidence, "backup", str(backup)))
    )
    step("stop source", lambda: source.compose("stop"))
    facts["restore"] = step(
        "restore into empty target",
        lambda: expect(
            target.recovery(evidence, "restore", str(backup), "--scratch", str(workdir / "verify"))
        ),
    )
    facts["refused_restore"] = step(
        "refuse restore into non-empty target",
        lambda: expect(target.recovery(evidence, "restore", str(backup)), succeeds=False),
    )
    facts["rebuild"] = step(
        "rebuild projections on target",
        lambda: expect(target.recovery(evidence, "rebuild-projections")),
    )
    facts["resume"] = step(
        "resume rebuild (idempotent)",
        lambda: expect(target.recovery(evidence, "rebuild-projections", "--resume")),
    )
    # Until the restored stack serves requests (a sign-in writes a session), nothing
    # may change authoritative data: the digest is the same at every step.
    rebuilt = facts["rebuild"]["result"]
    resumed = facts["resume"]["result"]
    digests = {
        facts["source_reconcile"]["result"]["authoritative_digest"],
        facts["backup"]["result"]["authoritative_digest"],
        facts["restore"]["result"]["authoritative_digest"],
        rebuilt["authoritative_digest_before"],
        rebuilt["authoritative_digest_after"],
        resumed["authoritative_digest_before"],
        resumed["authoritative_digest_after"],
    }
    if len(digests) != 1:
        raise DrillFailure(f"the authoritative digest changed during recovery: {digests}")
    facts["authoritative_digest"] = digests.pop()
    step("start restored stack", lambda: target.compose("up", "-d", "--wait"))
    facts["restored_http"] = step(
        "search and download on restored stack", lambda: check_service(target, seeded)
    )
    if facts["restored_http"] != facts["source_http"]:
        raise DrillFailure("the restored stack answers search differently from the source")
    facts["target_reconcile"] = step(
        "reconcile target", lambda: expect(target.recovery(evidence, "reconcile"))
    )


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--env-file", type=Path, required=True)
    parser.add_argument("--workdir", type=Path, required=True)
    parser.add_argument("--source-project", default=PREFIX)
    parser.add_argument("--target-project", default=f"{PREFIX}-restore")
    parser.add_argument("--report", type=Path, help="where to render the Markdown evidence")
    parser.add_argument("--keep", action="store_true", help="leave both projects for inspection")
    args = parser.parse_args()
    outcome = 1
    facts: dict[str, Any] = {}
    try:
        run(args, facts)
        outcome = 0
        log("drill passed")
    except DrillFailure as failure:
        log(f"drill FAILED: {failure}")
    finally:
        summary = args.workdir / "drill-summary.json"
        summary.write_text(json.dumps(facts, indent=2, sort_keys=True), "utf-8")
        if not args.keep:
            for name in (args.target_project, args.source_project):
                log(f"removing disposable project {name}")
                Project(name, args.env_file).compose(
                    "down", "--volumes", "--remove-orphans", check=False
                )
    evidence = facts.get("evidence_file")
    if outcome == 0 and args.report and evidence:
        subprocess.run(
            [
                *RECOVERY,
                "report",
                evidence,
                str(args.report),
                "--title",
                "RM-091 recovery drill evidence",
            ],
            check=True,
            cwd=ROOT,
        )
        publish(args.report, facts, args)
    return outcome


def publish(report: Path, facts: dict[str, Any], args: argparse.Namespace) -> None:
    """Lead the report with the drill's verdict and hide this machine's paths."""
    text = report.read_text("utf-8")
    for path, label in (
        (str(args.workdir.resolve()), "<workdir>"),
        (str(args.workdir), "<workdir>"),
        (str(args.env_file.resolve()), "<recovery.env>"),
        (str(args.env_file), "<recovery.env>"),
    ):
        text = text.replace(path, label)
    http = facts["restored_http"]
    lines = [
        "## Verdict",
        "",
        "The drill passed on the disposable Compose projects `researchmap-recovery` (source)"
        " and `researchmap-recovery-restore` (target), run with"
        " `python tests/recovery/recovery_drill.py --env-file <recovery.env>"
        " --workdir <workdir>`.",
        "",
        f"- **Authoritative digest:** `{facts['authoritative_digest']}`, identical at the"
        " source reconcile, the backup, the restore, and before and after both rebuilds.",
        "- **Projections:** the target's Neo4j started empty and its pgvector rows were"
        " cleared; both were rebuilt and reconciled in sync.",
        "- **Guard:** a second restore into the non-empty target was refused (`target_not_empty`).",
        f"- **Service:** the restored stack answered the same search ({http['total']}"
        f" results, `{http['search_mode']}`, same order and scores) as the source, and"
        f" served the uploaded file byte for byte (SHA-256 `{http['download_sha256']}`).",
        "",
        "| Drill step | Duration (s) |",
        "| --- | --- |",
        *(f"| {name} | {seconds} |" for name, seconds in facts["timings_seconds"].items()),
        "",
        "",
    ]
    title, _, rest = text.partition("\n\n")
    report.write_text(title + "\n\n" + "\n".join(lines) + rest, "utf-8")


if __name__ == "__main__":
    raise SystemExit(main())
