"""Public research access, read only from approved PublicationRecords (RM-071).

ADR-012: public services read the publication projection only. Nothing here joins
ResearchWork, submission, review, integrity or identity tables. A record is public while
it is not withdrawn and, for an ``ALL_CONTENT`` embargo, once its release is recorded.
Its file is public when full text was approved and any embargo has been released.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import ColumnElement, Connection, and_, case, exists, func, or_, select

from app.publication.embargo import not_withdrawn, released
from app.publication.tables import (
    publication_embargo_releases,
    publication_record_authors,
    publication_record_research_areas,
    publication_records,
    publication_requests,
)

PUBLIC_IDENTIFIER = re.compile(r"^RM-[0-9A-F]{32}$")
MAX_QUERY_CHARACTERS = 200
PAGE_SIZE = 20
MAX_PAGE_SIZE = 50

_records = publication_records
_release_time = (
    select(publication_embargo_releases.c.released_at)
    .where(publication_embargo_releases.c.publication_record_id == _records.c.id)
    .scalar_subquery()
)
_published_at = case(
    (_records.c.embargo_scope == "ALL_CONTENT", _release_time), else_=_records.c.created_at
)


def public_condition() -> ColumnElement[bool]:
    return and_(not_withdrawn(), or_(_records.c.embargo_scope != "ALL_CONTENT", released()))


def _file_available() -> ColumnElement[bool]:
    return and_(
        _records.c.full_text_permitted.is_(True),
        or_(_records.c.embargo_scope == "NONE", released()),
    )


@dataclass(frozen=True, slots=True)
class PublicFullText:
    available: bool
    media_type: str | None
    available_from: datetime | None


@dataclass(frozen=True, slots=True)
class PublicResearch:
    identifier: str
    title: str | None
    public_summary: str | None
    research_type: str | None
    output_type: str | None
    faculty: str | None
    department: str | None
    authors: tuple[str, ...]
    research_areas: tuple[str, ...]
    published_on: date
    full_text: PublicFullText


@dataclass(frozen=True, slots=True)
class PublicPage:
    items: tuple[PublicResearch, ...]
    total: int
    page: int
    page_size: int


@dataclass(frozen=True, slots=True)
class PublicAreaCount:
    name: str
    count: int


@dataclass(frozen=True, slots=True)
class PublicFile:
    identifier: str
    storage_id: str
    sha256: str
    media_type: str


def _like(text: str) -> str:
    escaped = text.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _matches(query: str) -> ColumnElement[bool]:
    pattern = _like(query)

    def contains(column: Any) -> ColumnElement[bool]:
        return func.lower(column).like(pattern, escape="\\")

    return or_(
        contains(_records.c.title),
        contains(_records.c.public_summary),
        contains(_records.c.faculty_name),
        contains(_records.c.department_name),
        exists(
            select(publication_record_authors.c.position).where(
                publication_record_authors.c.publication_record_id == _records.c.id,
                contains(publication_record_authors.c.display_name),
            )
        ),
        exists(
            select(publication_record_research_areas.c.position).where(
                publication_record_research_areas.c.publication_record_id == _records.c.id,
                contains(publication_record_research_areas.c.name),
            )
        ),
    )


def _hydrate(connection: Connection, rows: Sequence[Any]) -> tuple[PublicResearch, ...]:
    ids = [row.id for row in rows]
    authors: dict[Any, list[str]] = {record_id: [] for record_id in ids}
    areas: dict[Any, list[str]] = {record_id: [] for record_id in ids}
    if ids:
        for author in connection.execute(
            select(publication_record_authors)
            .where(publication_record_authors.c.publication_record_id.in_(ids))
            .order_by(publication_record_authors.c.position)
        ):
            authors[author.publication_record_id].append(author.display_name)
        for area in connection.execute(
            select(publication_record_research_areas)
            .where(publication_record_research_areas.c.publication_record_id.in_(ids))
            .order_by(publication_record_research_areas.c.position)
        ):
            areas[area.publication_record_id].append(area.name)
    return tuple(
        PublicResearch(
            identifier=row.public_identifier,
            title=row.title,
            public_summary=row.public_summary,
            research_type=row.research_type,
            output_type=row.output_type,
            faculty=row.faculty_name,
            department=row.department_name,
            authors=tuple(authors[row.id]),
            research_areas=tuple(areas[row.id]),
            published_on=row.published_at.date(),
            full_text=PublicFullText(
                available=bool(row.file_available),
                media_type=row.source_media_type if row.file_available else None,
                available_from=(
                    row.embargo_until
                    if row.full_text_permitted and not row.file_available
                    else None
                ),
            ),
        )
        for row in rows
    )


def _base() -> Any:
    return (
        select(
            _records.c.id,
            _records.c.public_identifier,
            _records.c.title,
            _records.c.public_summary,
            _records.c.research_type,
            _records.c.output_type,
            _records.c.faculty_name,
            _records.c.department_name,
            _records.c.full_text_permitted,
            _records.c.embargo_until,
            _published_at.label("published_at"),
            _file_available().label("file_available"),
            publication_requests.c.source_media_type,
        )
        .join(
            publication_requests,
            publication_requests.c.id == _records.c.publication_request_id,
        )
        .where(public_condition())
    )


def search_public_research(
    connection: Connection,
    *,
    query: str | None = None,
    author: str | None = None,
    area: str | None = None,
    faculty: str | None = None,
    department: str | None = None,
    without_faculty: bool = False,
    page: int = 1,
    page_size: int = PAGE_SIZE,
) -> PublicPage:
    conditions: list[ColumnElement[bool]] = [public_condition()]
    if query and query.strip():
        conditions.append(_matches(query.strip()[:MAX_QUERY_CHARACTERS]))
    if author and author.strip():
        conditions.append(
            exists(
                select(publication_record_authors.c.position).where(
                    publication_record_authors.c.publication_record_id == _records.c.id,
                    publication_record_authors.c.display_name == author.strip(),
                )
            )
        )
    if area and area.strip():
        conditions.append(
            exists(
                select(publication_record_research_areas.c.position).where(
                    publication_record_research_areas.c.publication_record_id == _records.c.id,
                    publication_record_research_areas.c.name == area.strip(),
                )
            )
        )
    # RM-097: the homepage's faculty and department links match one exact approved value.
    if faculty and faculty.strip():
        conditions.append(_records.c.faculty_name == faculty.strip())
    if department and department.strip():
        conditions.append(_records.c.department_name == department.strip())
    # The homepage's "Other departments": records published without their faculty.
    if without_faculty:
        conditions.append(_records.c.faculty_name.is_(None))
    total = connection.execute(
        select(func.count()).select_from(_records).where(*conditions)
    ).scalar_one()
    rows = connection.execute(
        _base()
        .where(*conditions)
        .order_by(_published_at.desc(), _records.c.public_identifier)
        .limit(page_size)
        .offset((page - 1) * page_size)
    ).all()
    return PublicPage(_hydrate(connection, rows), int(total), page, page_size)


def public_research(connection: Connection, identifier: str) -> PublicResearch | None:
    if not PUBLIC_IDENTIFIER.fullmatch(identifier):
        return None
    row = connection.execute(_base().where(_records.c.public_identifier == identifier)).first()
    return None if row is None else _hydrate(connection, [row])[0]


def public_file(connection: Connection, identifier: str) -> PublicFile | None:
    if not PUBLIC_IDENTIFIER.fullmatch(identifier):
        return None
    row = connection.execute(
        select(
            _records.c.public_identifier,
            _records.c.source_storage_id,
            _records.c.source_sha256,
            publication_requests.c.source_media_type,
        )
        .join(
            publication_requests,
            publication_requests.c.id == _records.c.publication_request_id,
        )
        .where(
            _records.c.public_identifier == identifier,
            public_condition(),
            _file_available(),
        )
    ).first()
    if row is None or row.source_storage_id is None or row.source_sha256 is None:
        return None
    return PublicFile(
        row.public_identifier, row.source_storage_id, row.source_sha256, row.source_media_type
    )


def public_research_areas(connection: Connection) -> tuple[PublicAreaCount, ...]:
    """Area names with the number of currently public records. Hidden records never count."""
    name = publication_record_research_areas.c.name
    rows = connection.execute(
        select(name, func.count(func.distinct(_records.c.id)))
        .join(_records, _records.c.id == publication_record_research_areas.c.publication_record_id)
        .where(public_condition())
        .group_by(name)
        .order_by(name)
    ).all()
    return tuple(PublicAreaCount(row[0], int(row[1])) for row in rows)


@dataclass(frozen=True, slots=True)
class PublicDepartmentCount:
    name: str
    count: int


@dataclass(frozen=True, slots=True)
class PublicFacultyCount:
    name: str
    count: int
    departments: tuple[PublicDepartmentCount, ...]


@dataclass(frozen=True, slots=True)
class PublicOrganizationCounts:
    faculties: tuple[PublicFacultyCount, ...]
    # Departments whose records were published without their faculty.
    other_departments: tuple[PublicDepartmentCount, ...]


def public_organization_counts(connection: Connection) -> PublicOrganizationCounts:
    """Currently public records by approved faculty and department names (RM-097).

    Only the display names a publication approved are counted; a name left out of a
    record is not inferred. Hidden records never count.
    """
    faculty_rows = connection.execute(
        select(_records.c.faculty_name, func.count())
        .where(public_condition(), _records.c.faculty_name.is_not(None))
        .group_by(_records.c.faculty_name)
    ).all()
    department_rows = connection.execute(
        select(_records.c.faculty_name, _records.c.department_name, func.count())
        .where(public_condition(), _records.c.department_name.is_not(None))
        .group_by(_records.c.faculty_name, _records.c.department_name)
    ).all()
    departments: dict[str | None, list[PublicDepartmentCount]] = {}
    for faculty, department, count in department_rows:
        departments.setdefault(faculty, []).append(PublicDepartmentCount(department, int(count)))

    def ordered(items: list[PublicDepartmentCount]) -> tuple[PublicDepartmentCount, ...]:
        return tuple(sorted(items, key=lambda item: (-item.count, item.name)))

    faculties = sorted(
        (
            PublicFacultyCount(name, int(count), ordered(departments.get(name, [])))
            for name, count in faculty_rows
        ),
        key=lambda item: (-item.count, item.name),
    )
    return PublicOrganizationCounts(tuple(faculties), ordered(departments.get(None, [])))
