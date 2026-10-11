from sqlalchemy import (
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    String,
    Table,
    UniqueConstraint,
    Uuid,
)

from app.system.database import metadata

_TIMESTAMP = DateTime(timezone=True)
_STATUS_CHECK = "status IN ('active', 'inactive')"

faculties = Table(
    "faculties",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code", String(20), nullable=False, unique=True),
    Column("name", String(200), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint(_STATUS_CHECK, name="status"),
)

departments = Table(
    "departments",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("faculty_id", Uuid(), ForeignKey("faculties.id"), nullable=False, index=True),
    Column("code", String(20), nullable=False),
    Column("name", String(200), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    UniqueConstraint("faculty_id", "code"),
    CheckConstraint(_STATUS_CHECK, name="status"),
)

academic_periods = Table(
    "academic_periods",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("code", String(20), nullable=False, unique=True),
    Column("name", String(200), nullable=False),
    Column("starts_on", Date(), nullable=False),
    Column("ends_on", Date(), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("ends_on > starts_on", name="date_range"),
    CheckConstraint(_STATUS_CHECK, name="status"),
)

# RM-105: Fall, Spring and Summer within an academic year, with dates the research
# administrator sets. At most one of each per year; never deleted, only deactivated.
semesters = Table(
    "semesters",
    metadata,
    Column("id", Uuid(), primary_key=True),
    Column("academic_period_id", Uuid(), ForeignKey("academic_periods.id"), nullable=False),
    Column("term", String(10), nullable=False),
    Column("starts_on", Date(), nullable=False),
    Column("ends_on", Date(), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", _TIMESTAMP, nullable=False),
    CheckConstraint("term IN ('FALL', 'SPRING', 'SUMMER')", name="term"),
    CheckConstraint("ends_on > starts_on", name="date_range"),
    CheckConstraint(_STATUS_CHECK, name="status"),
    UniqueConstraint("academic_period_id", "term"),
)
