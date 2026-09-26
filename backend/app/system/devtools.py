"""Non-production developer commands for the durable-work diagnostic.

    python -m app.system.devtools seed [--correlation-id UUID]
    python -m app.system.devtools status CORRELATION_ID
    python -m app.system.devtools reset --confirm

Seed and reset refuse to run unless RESEARCHMAP_ENV is explicitly set to
``development`` or ``test``; an unset variable is treated as unsafe.
"""

import argparse
import json
import logging
import os
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from sqlalchemy import delete

from app.system.database import create_database_engine
from app.system.diagnostics import describe_correlation, store_diagnostic_document
from app.system.observability import configure_json_logging
from app.system.settings import RuntimeSettings
from app.system.storage import LocalObjectStorage
from app.system.work import background_jobs, outbox_events, stored_objects

LOGGER = logging.getLogger("researchmap.devtools")
NON_PRODUCTION_ENVIRONMENTS = frozenset({"development", "test"})
REFUSED_EXIT_CODE = 2


class GuardRefused(RuntimeError):
    """Raised when a destructive or seeding command is not safe to run."""


def ensure_non_production(environ: Mapping[str, str], command: str) -> None:
    declared = environ.get("RESEARCHMAP_ENV", "").strip().lower()
    if declared not in NON_PRODUCTION_ENVIRONMENTS:
        raise GuardRefused(
            f"{command} is refused: RESEARCHMAP_ENV must be explicitly set to "
            f"development or test (found {declared or 'unset'!r})"
        )


def ensure_reset_allowed(environ: Mapping[str, str], *, confirmed: bool) -> None:
    ensure_non_production(environ, "reset")
    if not confirmed:
        raise GuardRefused("reset is refused: pass --confirm to delete development work state")


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m app.system.devtools")
    commands = parser.add_subparsers(dest="command", required=True)
    seed = commands.add_parser("seed", help="store a diagnostic document and queue its checks")
    seed.add_argument("--correlation-id", type=UUID, default=None)
    status = commands.add_parser("status", help="show durable records for one correlation id")
    status.add_argument("correlation_id", type=UUID)
    reset = commands.add_parser("reset", help="delete development work state and objects")
    reset.add_argument("--confirm", action="store_true")
    return parser


def _emit(payload: Mapping[str, object]) -> None:
    print(json.dumps(payload, default=str, sort_keys=True))


def run(argv: Sequence[str], environ: Mapping[str, str]) -> int:
    arguments = _parser().parse_args(argv)
    try:
        if arguments.command == "seed":
            ensure_non_production(environ, "seed")
        elif arguments.command == "reset":
            ensure_reset_allowed(environ, confirmed=arguments.confirm)
    except GuardRefused as refusal:
        print(str(refusal), file=sys.stderr)
        return REFUSED_EXIT_CODE

    settings = RuntimeSettings.from_environment(environ)
    engine = create_database_engine(settings.database_url)
    storage = LocalObjectStorage(Path(settings.document_storage_path))
    try:
        if arguments.command == "seed":
            correlation_id: UUID = arguments.correlation_id or uuid4()
            content = (
                "ResearchMAP storage diagnostic\n"
                f"created_at={datetime.now(UTC).isoformat()}\n"
                f"correlation_id={correlation_id}\n"
            ).encode()
            object_id = store_diagnostic_document(
                engine,
                storage,
                content,
                correlation_id=correlation_id,
                actor="system:devtools",
            )
            _emit({"correlation_id": str(correlation_id), "stored_object_id": str(object_id)})
        elif arguments.command == "status":
            with engine.connect() as connection:
                _emit(describe_correlation(connection, arguments.correlation_id))
        else:
            with engine.begin() as connection:
                jobs = connection.execute(delete(background_jobs)).rowcount
                events = connection.execute(delete(outbox_events)).rowcount
                objects = connection.execute(delete(stored_objects)).rowcount
            files = storage.purge()
            LOGGER.warning(
                "development work state reset",
                extra={"jobs": jobs, "outbox_events": events, "stored_objects": objects},
            )
            _emit(
                {"jobs": jobs, "outbox_events": events, "stored_objects": objects, "files": files}
            )
    finally:
        engine.dispose()
    return 0


def main() -> None:
    configure_json_logging(os.getenv("LOG_LEVEL", "INFO"))
    sys.exit(run(sys.argv[1:], os.environ))


if __name__ == "__main__":
    main()
