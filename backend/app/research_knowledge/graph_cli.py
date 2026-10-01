"""Guarded operator commands for graph lag, drift and deterministic rebuild."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from typing import Any
from uuid import uuid4

from app.identity.public import utc_now
from app.research_knowledge.graph_adapter import GraphAdapterUnavailable, Neo4jGraphAdapter
from app.research_knowledge.graph_operations import (
    projection_status,
    rebuild_graph,
    reconcile_graph,
)
from app.system.database import create_database_engine
from app.system.settings import RuntimeSettings

PRODUCTION_REBUILD_AUTHORIZATION = "RM-051-PRODUCTION-DERIVED-REBUILD"


def rebuild_authorized(
    environment: str, *, confirm: bool, production_authorization: str | None
) -> bool:
    if not confirm:
        return False
    return (
        environment != "production" or production_authorization == PRODUCTION_REBUILD_AUTHORIZATION
    )


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Inspect or rebuild the verified graph projection")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("status", help="show PostgreSQL-owned projection lag")
    commands.add_parser("reconcile", help="report managed Neo4j drift without changing it")
    rebuild = commands.add_parser("rebuild", help="replace only the managed Neo4j namespace")
    rebuild.add_argument("--confirm-derived-rebuild", action="store_true")
    rebuild.add_argument("--production-authorization")
    return parser


def _status_payload(settings: RuntimeSettings) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    try:
        with engine.connect() as connection:
            states = projection_status(connection)
        return {
            "status": "ok",
            "works": len(states),
            "lagged": sum(state.lagged for state in states),
            "items": [
                {
                    "research_work_id": str(state.research_work_id),
                    "status": state.status,
                    "lagged": state.lagged,
                    "attempts": state.attempts,
                    "failure_code": state.failure_code,
                    "desired_digest": state.desired_digest,
                    "projected_digest": state.projected_digest,
                    "requested_at": state.requested_at.isoformat(),
                    "completed_at": (
                        None if state.completed_at is None else state.completed_at.isoformat()
                    ),
                }
                for state in states
            ],
        }
    finally:
        engine.dispose()


def _graph(settings: RuntimeSettings) -> Neo4jGraphAdapter:
    return Neo4jGraphAdapter(
        settings.neo4j_uri,
        settings.neo4j_user,
        settings.neo4j_password,
        timeout_seconds=settings.dependency_timeout_seconds,
    )


def _reconcile_payload(settings: RuntimeSettings) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    graph = _graph(settings)
    try:
        with engine.connect() as connection:
            report = reconcile_graph(connection, graph)
        return {
            "status": "in_sync" if report.in_sync else "drifted",
            "works": len(report.work_reports),
            "extra_work_ids": [str(work_id) for work_id in report.extra_work_ids],
            "global_extra_nodes": len(report.extra_node_keys),
            "global_extra_relationships": len(report.extra_relationship_keys),
            "missing_nodes": sum(len(item.missing_nodes) for item in report.work_reports),
            "extra_nodes": sum(len(item.extra_nodes) for item in report.work_reports),
            "divergent_nodes": sum(len(item.divergent_nodes) for item in report.work_reports),
            "missing_relationships": sum(
                len(item.missing_relationships) for item in report.work_reports
            ),
            "extra_relationships": sum(
                len(item.extra_relationships) for item in report.work_reports
            ),
            "divergent_relationships": sum(
                len(item.divergent_relationships) for item in report.work_reports
            ),
        }
    finally:
        graph.close()
        engine.dispose()


def _rebuild_payload(settings: RuntimeSettings) -> dict[str, Any]:
    engine = create_database_engine(settings.database_url)
    graph = _graph(settings)
    correlation_id = uuid4()
    try:
        with (
            engine.connect().execution_options(isolation_level="REPEATABLE READ") as connection,
            connection.begin(),
        ):
            digests = rebuild_graph(
                connection,
                graph,
                correlation_id=correlation_id,
                now=utc_now(),
            )
        return {
            "status": "rebuilt",
            "works": len(digests),
            "correlation_id": str(correlation_id),
        }
    finally:
        graph.close()
        engine.dispose()


def main(argv: Sequence[str] | None = None, environ: Mapping[str, str] | None = None) -> int:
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
            payload = _rebuild_payload(settings)
    except GraphAdapterUnavailable:
        print(json.dumps({"status": "failed", "reason_code": "graph_unavailable"}))
        return 1
    print(json.dumps(payload, sort_keys=True))
    return 0 if payload.get("status") not in {"drifted", "failed"} else 1


if __name__ == "__main__":
    sys.exit(main())
