"""Development and test only: undo a committed import batch (RM-082, decision D3).

Production never deletes imported records; the compensating step there is
``supersede`` and correction through normal workflows (docs/development/historical-import.md).
In a development or test database a pilot rehearsal can be undone, but only while no
person has changed the imported records since commit:

- the batch is COMMITTED (not superseded);
- no audit record after the commit names its works or versions with a human actor;
- no imported work has moved past its imported workflow state.

The batch's works and everything that references them (participants, workflow,
submissions, versions, bindings, processing, search, graph state, derived evidence) are
removed in one transaction, and the batch returns to STAGED with its staged files and
decisions kept. Rows are removed with ``session_replication_role = replica``, which
needs a superuser and bypasses the immutability triggers, which is why this refuses to
run outside development and test. Afterwards, rebuild the derived graph projection
(``python -m app.research_knowledge.graph_cli rebuild``) to drop the removed works' nodes.

    python -m app.imports.rollback <batch-id> --confirm
"""

import argparse
import json
import os
import sys
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from sqlalchemy import Connection, Engine, bindparam, select, text, update

from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.imports.tables import import_batches, import_records
from app.system.database import create_database_engine
from app.system.settings import RuntimeSettings

ALLOWED_ENVIRONMENTS = frozenset({"development", "test"})
# Import provenance is kept and reset, never deleted with the works.
PRESERVED_TABLES = frozenset({"import_records", "import_batches"})


class RollbackRefused(Exception):
    """The batch cannot be rolled back; the message says why and is safe to show."""


@dataclass(slots=True)
class RollbackReport:
    batch_id: UUID
    research_works: int
    deleted: dict[str, int] = field(default_factory=dict[str, int])


_FOREIGN_KEYS = text(
    """
    SELECT con.conrelid::regclass::text AS child,
           child_column.attname AS child_column,
           con.confrelid::regclass::text AS parent,
           parent_column.attname AS parent_column
    FROM pg_constraint con
    JOIN pg_attribute child_column
      ON child_column.attrelid = con.conrelid AND child_column.attnum = con.conkey[1]
    JOIN pg_attribute parent_column
      ON parent_column.attrelid = con.confrelid AND parent_column.attnum = con.confkey[1]
    WHERE con.contype = 'f'
      AND con.connamespace = 'public'::regnamespace
    ORDER BY child, child_column
    """
)


def _references(connection: Connection) -> dict[str, list[tuple[str, str, str]]]:
    """Each table's referencing (child table, child column, parent column)."""
    found: dict[str, list[tuple[str, str, str]]] = {}
    for row in connection.execute(_FOREIGN_KEYS):
        found.setdefault(row.parent, []).append((row.child, row.child_column, row.parent_column))
    return found


def _delete(
    connection: Connection,
    references: dict[str, list[tuple[str, str, str]]],
    table: str,
    predicate: str,
    report: RollbackReport,
    path: tuple[str, ...] = (),
) -> None:
    """Delete rows matching ``predicate`` and, first, every row referencing them."""
    for child, child_column, parent_column in references.get(table, []):
        if child == table or child in path or child in PRESERVED_TABLES:
            continue
        _delete(
            connection,
            references,
            child,
            f'"{child_column}" IN (SELECT "{parent_column}" FROM {table} WHERE {predicate})',
            report,
            (*path, table),
        )
    removed = connection.execute(text(f"DELETE FROM {table} WHERE {predicate}")).rowcount
    if removed:
        report.deleted[table] = report.deleted.get(table, 0) + removed


def rollback_batch(
    engine: Engine, batch_id: UUID, *, environment: str, now: datetime | None = None
) -> RollbackReport:
    if environment not in ALLOWED_ENVIRONMENTS:
        raise RollbackRefused(
            "Import rollback is refused outside development and test. In production, "
            "supersede the batch and correct records through normal workflows."
        )
    current = now or utc_now()
    with engine.begin() as connection:
        batch = (
            connection.execute(
                select(import_batches).where(import_batches.c.id == batch_id).with_for_update()
            )
            .mappings()
            .first()
        )
        if batch is None:
            raise RollbackRefused("No such import batch.")
        if batch["state"] != "COMMITTED":
            raise RollbackRefused("Only a committed, not superseded, batch can be rolled back.")
        rows = connection.execute(
            select(import_records.c.research_work_id, import_records.c.submission_version_id).where(
                import_records.c.batch_id == batch_id, import_records.c.status == "COMMITTED"
            )
        ).all()
        work_ids = [row.research_work_id for row in rows]
        version_ids = [row.submission_version_id for row in rows]
        identifiers = [str(item) for item in (*work_ids, *version_ids)]
        changed = connection.execute(
            text(
                "SELECT count(*) FROM audit_records WHERE occurred_at > :committed"
                " AND actor_user_id IS NOT NULL"
                " AND (resource_id::text IN :ids OR details->>'research_work_id' IN :ids)"
            ).bindparams(bindparam("ids", expanding=True)),
            {"committed": batch["committed_at"], "ids": identifiers or [""]},
        ).scalar_one()
        moved = connection.execute(
            text(
                "SELECT count(*) FROM workflow_history h"
                " JOIN workflow_instances i ON i.id = h.instance_id"
                " WHERE h.revision > 0 AND i.research_work_id::text IN :ids"
            ).bindparams(bindparam("ids", expanding=True)),
            {"ids": [str(item) for item in work_ids] or [""]},
        ).scalar_one()
        if changed or moved:
            raise RollbackRefused(
                "People have changed the imported records since commit, so the batch "
                "can no longer be rolled back. Supersede it instead."
            )
        report = RollbackReport(batch_id=batch_id, research_works=len(work_ids))
        connection.execute(
            update(import_records)
            .where(import_records.c.batch_id == batch_id, import_records.c.status == "COMMITTED")
            .values(
                status="PENDING",
                research_work_id=None,
                submission_version_id=None,
                committed_at=None,
            )
        )
        connection.execute(
            update(import_batches)
            .where(import_batches.c.id == batch_id)
            .values(state="STAGED", committed_by=None, committed_at=None, updated_at=current)
        )
        if work_ids:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            predicate = "id IN (" + ", ".join(f"'{work_id}'" for work_id in work_ids) + ")"
            _delete(connection, _references(connection), "research_works", predicate, report)
            connection.execute(text("SET LOCAL session_replication_role = origin"))
        record_audit(
            connection,
            action="import_batch.rolled_back",
            resource_type="import_batch",
            resource_id=batch_id,
            actor_user_id=None,
            actor_role=None,
            occurred_at=current,
            details={"research_works": len(work_ids), "environment": environment},
        )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0] if __doc__ else None)
    parser.add_argument("batch_id", type=UUID)
    parser.add_argument("--confirm", action="store_true", help="Required: this deletes records.")
    arguments = parser.parse_args(argv)
    if not arguments.confirm:
        print("Refusing without --confirm.", file=sys.stderr)
        return 2
    settings = RuntimeSettings.from_environment()
    engine = create_database_engine(settings.database_url)
    try:
        report = rollback_batch(
            engine,
            arguments.batch_id,
            environment=os.getenv("RESEARCHMAP_ENV", settings.environment),
        )
    except RollbackRefused as error:
        print(str(error), file=sys.stderr)
        return 1
    finally:
        engine.dispose()
    print(
        json.dumps(
            {
                "batch_id": str(report.batch_id),
                "research_works": report.research_works,
                "deleted": report.deleted,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
