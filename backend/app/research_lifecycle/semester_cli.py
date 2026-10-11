"""Assign existing proposals and works to semesters (RM-105).

    python -m app.research_lifecycle.semester_cli assign            # report only
    python -m app.research_lifecycle.semester_cli assign --confirm  # assign

Run once, after the research administrator has defined the semesters. Only records with
no semester change:

- a proposal gets the semester containing its submission date, or its creation date if
  it was never submitted;
- a work gets its proposal's semester. Imported works have no proposal and keep none.

A date in no semester leaves the record as "No semester". One audit record holds the
counts. Running it again changes nothing that already has a semester.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from sqlalchemy import Connection, select, update

from app.governance_audit.public import record_audit
from app.identity.public import utc_now
from app.organization.public import list_semesters
from app.research_lifecycle.tables import research_proposals, research_works
from app.system.database import create_database_engine
from app.system.settings import RuntimeSettings


def assign(connection: Connection, *, apply: bool, now: datetime) -> dict[str, Any]:
    semesters = list_semesters(connection)
    proposals = connection.execute(
        select(
            research_proposals.c.id,
            research_proposals.c.submitted_at,
            research_proposals.c.created_at,
        ).where(research_proposals.c.semester_id.is_(None))
    ).all()
    assigned: dict[Any, Any] = {}
    for row in proposals:
        day = (row.submitted_at or row.created_at).date()
        found = next((item for item in semesters if item.starts_on <= day <= item.ends_on), None)
        if found is not None:
            assigned[row.id] = found.id
    if apply:
        for proposal_id, semester_id in assigned.items():
            connection.execute(
                update(research_proposals)
                .where(
                    research_proposals.c.id == proposal_id,
                    research_proposals.c.semester_id.is_(None),
                )
                .values(semester_id=semester_id)
            )
    proposal_semesters = dict(
        connection.execute(
            select(research_proposals.c.id, research_proposals.c.semester_id).where(
                research_proposals.c.semester_id.is_not(None)
            )
        ).all()
    )
    proposal_semesters.update(assigned)
    works = connection.execute(
        select(research_works.c.id, research_works.c.proposal_id).where(
            research_works.c.semester_id.is_(None), research_works.c.proposal_id.is_not(None)
        )
    ).all()
    work_assignments = {
        row.id: proposal_semesters[row.proposal_id]
        for row in works
        if row.proposal_id in proposal_semesters
    }
    if apply:
        for work_id, semester_id in work_assignments.items():
            connection.execute(
                update(research_works)
                .where(research_works.c.id == work_id, research_works.c.semester_id.is_(None))
                .values(semester_id=semester_id)
            )
    result = {
        "applied": apply,
        "proposals_without_semester": len(proposals),
        "proposals_assigned": len(assigned),
        "works_without_semester": len(works),
        "works_assigned": len(work_assignments),
    }
    if apply and (assigned or work_assignments):
        record_audit(
            connection,
            action="research.semesters_assigned",
            resource_type="research_lifecycle",
            resource_id=None,
            actor_user_id=None,
            actor_role="operator",
            occurred_at=now,
            details=result,
        )
    return result


def main(argv: Sequence[str] | None = None, environ: dict[str, str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Assign existing records to semesters.")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("assign", help="report, or with --confirm assign, semesters")
    run.add_argument("--confirm", action="store_true", help="write the assignments")
    args = parser.parse_args(argv)
    settings = RuntimeSettings.from_environment(environ)
    engine = create_database_engine(settings.database_url)
    try:
        with engine.begin() as connection:
            result = assign(connection, apply=args.confirm, now=utc_now())
    finally:
        engine.dispose()
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
