"""Supervisors also examine: retire the Reviewer / Examiner role (RM-100).

Owner decision, 2026-10-08: the Supervisor role gains every Reviewer / Examiner ability,
and one person may be both the supervisor and the examiner of a work.

Every Reviewer / Examiner grant becomes a Supervisor grant:

- A grant beside an unrevoked Supervisor grant for the same person and scope (the unique
  index allows at most one) is folded into it and revoked. So that nobody loses authority,
  the Supervisor grant's period first widens to cover what remains of the reviewer
  period. The two must overlap or touch; otherwise the upgrade refuses rather than grant
  a role across a gap. Sessions, remembered roles, agent connections and authorization
  codes that used the reviewer grant then move to the Supervisor grant, so nobody is
  signed out. A reviewer grant that has already ended keeps its references and widens
  nothing.
- Any other grant, ended and revoked history included, is converted in place, so what
  pointed at it keeps working and examiner assignments stay eligible.

Each change appends an ``identity.role_migrated`` audit record; earlier audit records are
untouched. ``rm100_reviewer_grants`` keeps what each grant was, which references moved
and any widened period, for the downgrade.

The downgrade restores the role, every grant, each moved reference and each widened
period (where nothing has changed them since). It is refused while a work has the same
person as both supervisor and examiner, or an examiner who never held the old role: the
earlier rules could not represent either.

Revision ID: 20261024_0033
Revises: 20261023_0032
"""

from datetime import UTC, datetime
from typing import Any
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "20261024_0033"
down_revision = "20261023_0032"
branch_labels = None
depends_on = None

_JSON = sa.JSON().with_variant(postgresql.JSONB(), "postgresql")
_TIMESTAMP = sa.DateTime(timezone=True)


def _role_id(code: str) -> UUID:
    # As seeded by 20260926_0003.
    return uuid5(NAMESPACE_URL, f"researchmap:role:{code}")


REVIEWER = _role_id("reviewer")
SUPERVISOR = _role_id("supervisor")

roles = sa.table(
    "roles",
    sa.column("id", sa.Uuid()),
    sa.column("code", sa.String()),
    sa.column("name", sa.String()),
    sa.column("scope_level", sa.String()),
)
user_roles = sa.table(
    "user_roles",
    sa.column("id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()),
    sa.column("role_id", sa.Uuid()),
    sa.column("faculty_id", sa.Uuid()),
    sa.column("department_id", sa.Uuid()),
    sa.column("starts_at", _TIMESTAMP),
    sa.column("ends_at", _TIMESTAMP),
    sa.column("revoked_at", _TIMESTAMP),
    sa.column("revoked_by", sa.Uuid()),
)
audit_records = sa.table(
    "audit_records",
    sa.column("id", sa.Uuid()),
    sa.column("occurred_at", _TIMESTAMP),
    sa.column("actor_user_id", sa.Uuid()),
    sa.column("actor_role", sa.String()),
    sa.column("action", sa.String()),
    sa.column("resource_type", sa.String()),
    sa.column("resource_id", sa.Uuid()),
    sa.column("details", _JSON),
)
work_assignments = sa.table(
    "work_assignments",
    sa.column("research_work_id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()),
    sa.column("role", sa.String()),
    sa.column("ended_at", _TIMESTAMP),
)
# Every column that names a role grant, as (table, column); each table's key is id.
GRANT_REFERENCES = (
    ("users", "last_active_role_assignment_id"),
    ("auth_sessions", "active_role_assignment_id"),
    ("agent_connections", "role_assignment_id"),
    ("agent_authorization_codes", "role_assignment_id"),
)


def _records_table() -> sa.Table:
    return sa.Table(
        "rm100_reviewer_grants",
        sa.MetaData(),
        sa.Column("user_role_id", sa.Uuid(), nullable=False),
        # converted: now a Supervisor grant; deduplicated: revoked in favour of kept_id.
        sa.Column("outcome", sa.String(20), nullable=False),
        sa.Column("kept_user_role_id", sa.Uuid()),
        sa.Column("migrated_at", _TIMESTAMP, nullable=False),
        # [{"table", "column", "id"}]: rows moved from this grant to the kept one.
        sa.Column("moved_references", _JSON, nullable=False),
        # The kept grant's period before and after widening, when it widened.
        sa.Column("kept_window", _JSON),
        sa.PrimaryKeyConstraint("user_role_id", name="pk_rm100_reviewer_grants"),
    )


def _audit(
    connection: sa.Connection, now: datetime, action: str, row: Any, details: dict[str, Any]
) -> None:
    connection.execute(
        audit_records.insert().values(
            id=uuid4(),
            occurred_at=now,
            actor_user_id=None,
            actor_role=None,
            action=action,
            resource_type="user",
            resource_id=row.user_id,
            details={"assignment_id": str(row.id), "change": "RM-100", **details},
        )
    )


def _utc(value: datetime) -> datetime:
    # SQLite returns naive UTC values; PostgreSQL returns aware ones in the session zone.
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _optional_utc(value: datetime | None) -> datetime | None:
    return None if value is None else _utc(value)


def _iso(value: datetime | None) -> str | None:
    return None if value is None else _utc(value).isoformat()


def _parsed(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _same_scope(row: Any) -> sa.ColumnElement[bool]:
    return sa.and_(
        user_roles.c.faculty_id.is_(None)
        if row.faculty_id is None
        else user_roles.c.faculty_id == row.faculty_id,
        user_roles.c.department_id.is_(None)
        if row.department_id is None
        else user_roles.c.department_id == row.department_id,
    )


def _widened(grant: Any, kept: Any, now: datetime) -> tuple[datetime, datetime | None] | None:
    """The kept grant's period, widened to cover what remains of ``grant``'s.

    None when no widening is needed. Periods are half-open, an ``ends_at`` of None meaning
    open-ended. Refuses when the two periods are separated by a gap: widening across it
    would grant a role nobody held then.
    """
    grant_end = _optional_utc(grant.ends_at)
    if grant_end is not None and grant_end <= now:
        return None  # Ended: there is no authority left to preserve.
    remaining_start = max(_utc(grant.starts_at), now)
    kept_start, kept_end = _utc(kept.starts_at), _optional_utc(kept.ends_at)
    touches = (grant_end is None or kept_start <= grant_end) and (
        kept_end is None or remaining_start <= kept_end
    )
    if not touches:
        raise RuntimeError(
            f"Cannot upgrade RM-100: Reviewer / Examiner grant {grant.id} and Supervisor "
            f"grant {kept.id} cover separate periods. Align their dates or revoke one first."
        )
    start = min(kept_start, remaining_start)
    end = None if kept_end is None or grant_end is None else max(kept_end, grant_end)
    return None if (start, end) == (kept_start, kept_end) else (start, end)


def _move_references(connection: sa.Connection, source: UUID, target: UUID) -> list[dict[str, str]]:
    moved: list[dict[str, str]] = []
    for table, column in GRANT_REFERENCES:
        rows = sa.table(table, sa.column("id", sa.Uuid()), sa.column(column, sa.Uuid()))
        for row_id in connection.execute(
            sa.select(rows.c.id).where(rows.c[column] == source)
        ).scalars():
            moved.append({"table": table, "column": column, "id": str(row_id)})
        connection.execute(rows.update().where(rows.c[column] == source).values({column: target}))
    return moved


def upgrade() -> None:
    connection = op.get_bind()
    now = datetime.now(UTC)
    records = _records_table()
    records.create(connection)

    grants = connection.execute(
        sa.select(user_roles).where(user_roles.c.role_id == REVIEWER).order_by(user_roles.c.id)
    ).all()
    for grant in grants:
        kept = None
        if grant.revoked_at is None:
            kept = connection.execute(
                sa.select(user_roles).where(
                    user_roles.c.user_id == grant.user_id,
                    user_roles.c.role_id == SUPERVISOR,
                    user_roles.c.revoked_at.is_(None),
                    _same_scope(grant),
                )
            ).one_or_none()
        moved: list[dict[str, str]] = []
        window: dict[str, list[str | None]] | None = None
        if kept is not None:
            widened = _widened(grant, kept, now)
            if widened is not None:
                window = {
                    "original": [_iso(kept.starts_at), _iso(kept.ends_at)],
                    "widened": [_iso(widened[0]), _iso(widened[1])],
                }
                connection.execute(
                    user_roles.update()
                    .where(user_roles.c.id == kept.id)
                    .values(starts_at=widened[0], ends_at=widened[1])
                )
            ended = grant.ends_at is not None and _utc(grant.ends_at) <= now
            if not ended:
                moved = _move_references(connection, grant.id, kept.id)
            connection.execute(
                user_roles.update()
                .where(user_roles.c.id == grant.id)
                # Revoked first, so it cannot collide with the kept Supervisor grant.
                .values(revoked_at=now, revoked_by=None, role_id=SUPERVISOR)
            )
            outcome = "deduplicated"
        else:
            connection.execute(
                user_roles.update().where(user_roles.c.id == grant.id).values(role_id=SUPERVISOR)
            )
            outcome = "converted"
        connection.execute(
            records.insert().values(
                user_role_id=grant.id,
                outcome=outcome,
                kept_user_role_id=None if kept is None else kept.id,
                migrated_at=now,
                moved_references=moved,
                # SQL NULL, not a JSON null, when the kept grant did not widen.
                kept_window=sa.null() if window is None else window,
            )
        )
        _audit(
            connection,
            now,
            "identity.role_migrated",
            grant,
            {
                "from_role_code": "reviewer",
                "to_role_code": "supervisor",
                "outcome": outcome,
                "kept_assignment_id": None if kept is None else str(kept.id),
                "kept_period_widened": window is not None,
                "moved_references": len(moved),
            },
        )

    connection.execute(roles.delete().where(roles.c.id == REVIEWER))
    op.drop_index("uq_work_assignments_active_person", table_name="work_assignments")


def _restore_kept_window(connection: sa.Connection, kept_id: UUID, window: Any) -> None:
    """Narrow the kept grant back, unless someone has changed its period since."""
    kept = connection.execute(sa.select(user_roles).where(user_roles.c.id == kept_id)).one()
    widened = [_parsed(value) for value in window["widened"]]
    if [_utc(kept.starts_at), _optional_utc(kept.ends_at)] != widened:
        return
    start, end = (_parsed(value) for value in window["original"])
    connection.execute(
        user_roles.update().where(user_roles.c.id == kept_id).values(starts_at=start, ends_at=end)
    )


def _restore_references(connection: sa.Connection, record: Any) -> None:
    """Point each moved row back at the restored grant, if it still names the kept one."""
    for item in record.moved_references:
        table, column = item["table"], item["column"]
        if (table, column) not in GRANT_REFERENCES:
            raise RuntimeError(f"Unexpected RM-100 reference record: {table}.{column}")
        rows = sa.table(table, sa.column("id", sa.Uuid()), sa.column(column, sa.Uuid()))
        connection.execute(
            rows.update()
            .where(rows.c.id == UUID(item["id"]), rows.c[column] == record.kept_user_role_id)
            .values({column: record.user_role_id})
        )


def downgrade() -> None:
    connection = op.get_bind()
    records = _records_table()
    both = work_assignments.alias("both")
    doubled = connection.execute(
        sa.select(sa.func.count())
        .select_from(work_assignments)
        .join(
            both,
            sa.and_(
                both.c.research_work_id == work_assignments.c.research_work_id,
                both.c.user_id == work_assignments.c.user_id,
                both.c.role != work_assignments.c.role,
                both.c.ended_at.is_(None),
            ),
        )
        .where(work_assignments.c.ended_at.is_(None))
    ).scalar_one()
    if doubled:
        raise RuntimeError(
            "Cannot downgrade RM-100: someone is both supervisor and examiner of a work. "
            "End one of those assignments first."
        )
    held_before = sa.select(user_roles.c.user_id).join(
        records, records.c.user_role_id == user_roles.c.id
    )
    unheld = connection.execute(
        sa.select(sa.func.count())
        .select_from(work_assignments)
        .where(
            work_assignments.c.role == "examiner",
            work_assignments.c.ended_at.is_(None),
            work_assignments.c.user_id.not_in(held_before),
        )
    ).scalar_one()
    if unheld:
        raise RuntimeError(
            "Cannot downgrade RM-100: an active examiner never held the Reviewer / Examiner "
            "role. Reassign or end that examiner assignment first."
        )

    now = datetime.now(UTC)
    op.create_index(
        "uq_work_assignments_active_person",
        "work_assignments",
        ["research_work_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("ended_at IS NULL"),
        sqlite_where=sa.text("ended_at IS NULL"),
    )
    connection.execute(
        roles.insert().values(
            id=REVIEWER, code="reviewer", name="Reviewer / Examiner", scope_level="department"
        )
    )
    for record in connection.execute(sa.select(records)).all():
        grant = connection.execute(
            sa.select(user_roles).where(user_roles.c.id == record.user_role_id)
        ).one()
        restore: dict[str, Any] = {"role_id": REVIEWER}
        # Undo only the migration's own revocation, not a later one.
        if (
            record.outcome == "deduplicated"
            and grant.revoked_by is None
            and grant.revoked_at is not None
            and _utc(grant.revoked_at) == _utc(record.migrated_at)
        ):
            restore |= {"revoked_at": None}
        connection.execute(user_roles.update().where(user_roles.c.id == grant.id).values(restore))
        if record.kept_window is not None:
            _restore_kept_window(connection, record.kept_user_role_id, record.kept_window)
        _restore_references(connection, record)
        _audit(
            connection,
            now,
            "identity.role_migration_reverted",
            grant,
            {"from_role_code": "supervisor", "to_role_code": "reviewer"},
        )
    records.drop(connection)
