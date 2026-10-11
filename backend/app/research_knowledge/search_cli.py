"""Guarded operator commands for the pgvector projections' state, drift and rebuild.

    python -m app.research_knowledge.search_cli status
    python -m app.research_knowledge.search_cli reconcile
    python -m app.research_knowledge.search_cli rebuild --confirm-derived-rebuild [--resume]

Rebuild runs where the embedding model is installed: the worker image.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from app.identity.public import utc_now
from app.intelligence.embeddings import (
    EmbedderProvider,
    ModelUnavailableError,
    OnnxEmbedder,
)
from app.intelligence.model import BASELINE_MODEL
from app.research_knowledge.graph_cli import rebuild_authorized
from app.research_knowledge.search_operations import (
    projection_counts,
    rebuild_search,
    reconcile_search,
)
from app.system.database import create_database_engine
from app.system.settings import RuntimeSettings


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect or rebuild the search projections")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="count derived rows and search states")
    commands.add_parser("reconcile", help="report projection drift without changing it")
    rebuild = commands.add_parser("rebuild", help="clear and recompute the derived rows")
    rebuild.add_argument("--confirm-derived-rebuild", action="store_true")
    rebuild.add_argument("--production-authorization")
    rebuild.add_argument(
        "--resume", action="store_true", help="keep versions already current; do not clear"
    )
    return parser


def _status_payload(settings: RuntimeSettings) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            return {"status": "ok", "counts": projection_counts(connection)}
    finally:
        engine.dispose()


def _reconcile_payload(settings: RuntimeSettings) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            report = reconcile_search(connection)
        return {
            "status": "in_sync" if report.in_sync else "drifted",
            "expected": report.expected,
            "missing": [str(item) for item in report.missing],
            "stale": [str(item) for item in report.stale],
            "not_ready": [str(item) for item in report.not_ready],
            "unembedded": [str(item) for item in report.unembedded],
            "extra": [str(item) for item in report.extra],
            "mismatched_chunk_embeddings": report.mismatched_chunk_embeddings,
            "index_versions": [str(item) for item in report.index_versions],
        }
    finally:
        engine.dispose()


def _rebuild_payload(
    settings: RuntimeSettings, embedders: EmbedderProvider, *, resume: bool
) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    try:
        result = rebuild_search(engine, embedders, now=utc_now, resume=resume)
        return {
            "status": "rebuilt",
            "cleared": result.cleared,
            "projected": result.projected,
            "skipped": result.skipped,
        }
    finally:
        engine.dispose()


def main(
    argv: Sequence[str] | None = None,
    environ: Mapping[str, str] | None = None,
    embedders: EmbedderProvider | None = None,
) -> int:
    args = _parser().parse_args(argv)
    settings = RuntimeSettings.from_environment(environ)
    if args.command == "rebuild" and not rebuild_authorized(
        settings.environment,
        confirm=args.confirm_derived_rebuild,
        production_authorization=args.production_authorization,
    ):
        print(
            json.dumps(
                {
                    "status": "refused",
                    "reason_code": (
                        "production_authorization_required"
                        if settings.environment == "production"
                        else "confirmation_required"
                    ),
                }
            )
        )
        return 2
    try:
        if args.command == "status":
            payload = _status_payload(settings)
        elif args.command == "reconcile":
            payload = _reconcile_payload(settings)
        else:
            model_dir = Path(settings.overlap_model_dir)
            payload = _rebuild_payload(
                settings,
                embedders
                or EmbedderProvider(
                    lambda: OnnxEmbedder(model_dir, threads=settings.model_threads),
                    spec=BASELINE_MODEL,
                ),
                resume=args.resume,
            )
    except ModelUnavailableError:
        print(json.dumps({"status": "failed", "reason_code": "model_unavailable"}))
        return 1
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("status") not in {"drifted", "failed"} else 1


if __name__ == "__main__":
    sys.exit(main())
