"""Semesters, the semester of proposals and works, and the queue filters (RM-105)."""

from datetime import date
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf, current_semester
from conftest import AppFactory
from research_support import Actor, approved_work, grant, person, science
from sqlalchemy import Engine, select, text, update

from app.governance_audit.public import audit_trail
from app.identity.public import utc_now
from app.organization.public import SemesterRef, default_semester
from app.research_lifecycle.semester_cli import assign
from app.research_lifecycle.tables import research_proposals, research_works

pytestmark = pytest.mark.postgres

PROPOSAL = {
    "research_type": "BSC_PROJECT",
    "title": "Campus energy study",
    "abstract": "Campus buildings use most of the university's energy.",
    "keywords": ["energy demand"],
    "methodology_summary": "Six-week deployment of 40 sensor nodes.",
}


@pytest.fixture
def curator(app_factory: AppFactory, people: dict[str, UUID]) -> Actor:
    person(app_factory, "archivist", "Ari Archivist", [{"role_code": "research_administrator"}])
    return Actor(app_factory(), "archivist")


def send(actor: Actor, method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    return actor.client.request(method, url, json=payload, headers=csrf(actor.me))


def period(curator: Actor, code: str, first: int) -> str:
    created = send(
        curator,
        "POST",
        f"{API}/admin/academic-periods",
        {
            "code": code,
            "name": f"Academic year {code}",
            "starts_on": f"{first}-09-01",
            "ends_on": f"{first + 1}-08-31",
        },
    )
    assert created.status_code == 201, created.text
    return str(body(created)["id"])


def semester(curator: Actor, period_id: str, term: str, starts_on: str, ends_on: str) -> Any:
    return send(
        curator,
        "POST",
        f"{API}/admin/semesters",
        {"academic_period_id": period_id, "term": term, "starts_on": starts_on, "ends_on": ends_on},
    )


def draft(actor: Actor, **fields: Any) -> Any:
    return actor.client.post(f"{API}/proposals", json=PROPOSAL | fields, headers=csrf(actor.me))


def no_semester(database: Engine, work_id: str) -> None:
    """A work approved before semesters existed."""
    with database.begin() as connection:
        connection.execute(
            update(research_works)
            .where(research_works.c.id == UUID(work_id))
            .values(semester_id=None)
        )


# --- Semesters ----------------------------------------------------------------------------


def test_research_administrators_define_semesters_inside_each_academic_year(
    curator: Actor, database: Engine
) -> None:
    period_id = period(curator, "2030-31", 2030)

    fall = semester(curator, period_id, "FALL", "2030-09-01", "2030-12-20")
    assert fall.status_code == 201, fall.text
    created = body(fall)
    assert created | {"id": None} == {
        "id": None,
        "academic_period_id": period_id,
        "academic_period_code": "2030-31",
        "term": "FALL",
        "name": "Fall 2030",
        "starts_on": "2030-09-01",
        "ends_on": "2030-12-20",
        "status": "active",
        "selectable": True,
        "default": False,
    }

    duplicate = semester(curator, period_id, "FALL", "2031-06-01", "2031-08-01")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "semester_exists"
    for term, starts_on, ends_on, code in (
        ("SPRING", "2031-01-10", "2031-09-15", "semester_outside_period"),
        ("SPRING", "2030-12-01", "2031-05-31", "semester_overlap"),
        ("SPRING", "2031-05-31", "2031-01-10", "invalid_dates"),
    ):
        refused = semester(curator, period_id, term, starts_on, ends_on)
        assert refused.status_code == 422, (code, refused.text)
        assert refused.json()["error"]["code"] == code
    missing = semester(curator, str(uuid4()), "SPRING", "2031-01-10", "2031-05-31")
    assert missing.json()["error"]["code"] == "invalid_academic_period"

    spring = semester(curator, period_id, "SPRING", "2031-01-10", "2031-05-31")
    assert spring.status_code == 201, spring.text
    moved = send(
        curator,
        "PATCH",
        f"{API}/admin/semesters/{created['id']}",
        {"ends_on": "2031-01-15"},
    )
    assert moved.json()["error"]["code"] == "semester_overlap"
    closed = send(
        curator, "PATCH", f"{API}/admin/semesters/{created['id']}", {"status": "inactive"}
    )
    assert closed.status_code == 200, closed.text
    assert body(closed)["status"] == "inactive"
    assert body(closed)["selectable"] is False
    assert send(curator, "PATCH", f"{API}/admin/semesters/{uuid4()}", {}).status_code == 404

    listed = curator.client.get(f"{API}/semesters", params={"academic_period_id": period_id})
    assert [item["name"] for item in body(listed)["items"]] == ["Spring 2031", "Fall 2030"]
    selectable = curator.client.get(
        f"{API}/semesters", params={"academic_period_id": period_id, "selectable": "true"}
    )
    assert [item["name"] for item in body(selectable)["items"]] == ["Spring 2031"]

    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(created["id"]))
    assert [record.action for record in trail] == [
        "organization.semester_created",
        "organization.semester_updated",
    ]
    assert trail[0].details == {"code": "2030-31/FALL"}
    assert trail[1].details == {"before": {"status": "active"}, "after": {"status": "inactive"}}


def _semester(term: str, starts_on: date, ends_on: date, status: str = "active") -> SemesterRef:
    return SemesterRef(
        id=uuid4(),
        academic_period_id=uuid4(),
        academic_period_code="2030-31",
        term=term,
        starts_on=starts_on,
        ends_on=ends_on,
        status=status,
        period_status="active",
    )


def test_the_form_preselects_the_semester_containing_today_otherwise_the_next() -> None:
    fall = _semester("FALL", date(2030, 9, 1), date(2030, 12, 20))
    spring = _semester("SPRING", date(2031, 1, 10), date(2031, 5, 31))
    closed = _semester("SUMMER", date(2031, 6, 1), date(2031, 8, 31), status="inactive")
    choices = [closed, spring, fall]

    assert default_semester(choices, date(2030, 10, 1)) == fall
    assert default_semester(choices, date(2030, 12, 28)) == spring
    assert default_semester(choices, date(2031, 6, 15)) is None


# --- Proposals and works ------------------------------------------------------------------


def test_a_proposal_needs_a_current_or_upcoming_semester_and_its_work_inherits_it(
    app_factory: AppFactory, curator: Actor, database: Engine
) -> None:
    researcher = Actor(app_factory(), "researcher")
    current = current_semester(researcher.client)
    past_period = period(curator, "2020-21", 2020)
    ended = body(semester(curator, past_period, "FALL", "2020-09-01", "2020-12-20"))["id"]

    missing = draft(researcher)
    assert missing.status_code == 422
    for refused in (ended, str(uuid4())):
        response = draft(researcher, semester_id=refused)
        assert response.status_code == 422
        assert response.json()["error"]["details"]["field_errors"] == [
            {"field": "body.semester_id", "message": "Choose a current or upcoming semester."}
        ]

    created = draft(researcher, semester_id=current)
    assert created.status_code == 201, created.text
    proposal = body(created)
    assert proposal["semester"]["id"] == current

    with database.connect() as connection:
        other = connection.execute(
            text(
                "SELECT id FROM semesters WHERE id <> :current AND ends_on >= CURRENT_DATE "
                "AND status = 'active' ORDER BY starts_on LIMIT 1"
            ),
            {"current": current},
        ).scalar()
    path = f"{API}/proposals/{proposal['id']}/semester"
    if other is not None:
        changed = researcher.client.put(
            path, json={"semester_id": str(other)}, headers=csrf(researcher.me)
        )
        assert changed.status_code == 200, changed.text
        assert body(changed)["semester"]["id"] == str(other)
        back = researcher.client.put(
            path, json={"semester_id": current}, headers=csrf(researcher.me)
        )
        assert back.status_code == 200
    stranger = Actor(app_factory(), "mathematician")
    assert (
        stranger.client.put(path, json={"semester_id": current}, headers=csrf(stranger.me))
    ).status_code == 404
    assert (
        researcher.client.put(path, json={"semester_id": ended}, headers=csrf(researcher.me))
    ).status_code == 422

    submitted = researcher.client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(researcher.me),
    )
    assert submitted.status_code == 200, submitted.text
    locked = researcher.client.put(path, json={"semester_id": current}, headers=csrf(researcher.me))
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "proposal_not_editable"

    reviewer = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    decision = reviewer.client.post(
        f"{API}/proposal-versions/{proposal['current_revision']['id']}/reviews",
        json={"decision": "approve"},
        headers=csrf(reviewer.me),
    )
    assert decision.status_code == 201, decision.text
    work_id = UUID(body(decision)["research_work"]["id"])
    shown = body(researcher.client.get(f"{API}/research-works/{work_id}"))
    assert shown["semester"]["id"] == current
    with database.connect() as connection:
        assert connection.execute(
            select(research_works.c.semester_id).where(research_works.c.id == work_id)
        ).scalar_one() == UUID(current)
        actions = [
            record.action for record in audit_trail(connection, resource_id=UUID(proposal["id"]))
        ]
    assert ("proposal.semester_changed" in actions) is (other is not None)


def test_a_revision_save_changes_the_semester_with_it_or_not_at_all(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    assert people
    researcher = Actor(app_factory(), "researcher")
    current = current_semester(researcher.client)
    with database.connect() as connection:
        other = str(
            connection.execute(
                text(
                    "SELECT id FROM semesters WHERE id <> :current AND ends_on >= CURRENT_DATE"
                    " AND status = 'active' ORDER BY starts_on LIMIT 1"
                ),
                {"current": current},
            ).scalar_one()
        )
    proposal = body(draft(researcher, semester_id=current))
    path = f"{API}/proposals/{proposal['id']}/versions"
    revision = {key: PROPOSAL[key] for key in ("title", "abstract", "keywords")} | {
        "methodology_summary": PROPOSAL["methodology_summary"],
        "semester_id": other,
    }

    stale = researcher.client.post(
        path, json=revision | {"base_version_number": 7}, headers=csrf(researcher.me)
    )
    assert stale.status_code == 409, stale.text
    unchanged = body(researcher.client.get(f"{API}/proposals/{proposal['id']}"))
    assert unchanged["semester"]["id"] == current
    assert unchanged["current_version_number"] == 1

    # Only the semester changed: it moves, and no revision is saved.
    moved = researcher.client.post(
        path, json=revision | {"base_version_number": 1}, headers=csrf(researcher.me)
    )
    assert moved.status_code == 201, moved.text
    assert body(moved)["semester"]["id"] == other
    assert body(moved)["current_version_number"] == 1

    # Unchanged content with the same semester is still refused.
    nothing = researcher.client.post(
        path, json=revision | {"base_version_number": 1}, headers=csrf(researcher.me)
    )
    assert nothing.json()["error"]["code"] == "revision_unchanged"

    saved = researcher.client.post(
        path,
        json=revision
        | {"base_version_number": 1, "title": "Campus energy demand", "semester_id": current},
        headers=csrf(researcher.me),
    )
    assert saved.status_code == 201, saved.text
    assert body(saved)["semester"]["id"] == current
    assert body(saved)["current_version_number"] == 2
    with database.connect() as connection:
        actions = [
            record.action for record in audit_trail(connection, resource_id=UUID(proposal["id"]))
        ]
    assert actions.count("proposal.semester_changed") == 2


# --- Filters ------------------------------------------------------------------------------


def test_portfolio_and_summary_filter_by_research_type_and_semester(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    assert people
    bsc = approved_work(app_factory)
    masters = approved_work(app_factory, research_type="MASTERS_THESIS")
    no_semester(database, masters)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    current = current_semester(coordinator.client)

    def listed(**params: str) -> list[str]:
        response = coordinator.client.get(
            f"{API}/research-works", params={"view": "department"} | params
        )
        assert response.status_code == 200, response.text
        return [item["id"] for item in body(response)["items"]]

    assert set(listed()) == {bsc, masters}
    assert listed(research_type="BSC_PROJECT") == [bsc]
    assert listed(semester=current) == [bsc]
    assert listed(semester="none") == [masters]
    assert listed(research_type="BSC_PROJECT", semester="none") == []
    page = body(coordinator.client.get(f"{API}/research-works", params={"view": "department"}))
    chips = {item["id"]: item["semester"] for item in page["items"]}
    assert chips[masters] is None
    assert chips[bsc]["id"] == current
    assert chips[bsc]["name"].split()[0] in {"Fall", "Spring", "Summer"}

    bad = coordinator.client.get(f"{API}/research-works", params={"semester": "last-year"})
    assert bad.status_code == 422
    assert bad.json()["error"]["code"] == "validation_failed"

    summary = coordinator.client.get(f"{API}/research-works/summary", params={"semester": current})
    assert summary.status_code == 200, summary.text
    department = next(view for view in body(summary)["views"] if view["key"] == "department")
    assert department["count"] == 1
    assert department["by_research_type"] == {
        "BSC_PROJECT": 1,
        "MASTERS_THESIS": 0,
        "FACULTY_RESEARCH": 0,
    }
    every = body(coordinator.client.get(f"{API}/research-works/summary"))
    department = next(view for view in every["views"] if view["key"] == "department")
    assert department["by_research_type"]["MASTERS_THESIS"] == 1


def test_the_system_administrator_sees_no_research(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    assert people
    approved_work(app_factory)
    admin = Actor(app_factory(), "admin")

    portfolio = admin.client.get(f"{API}/research-works", params={"semester": "none"})
    assert portfolio.status_code == 422
    assert portfolio.json()["error"]["details"] == {"views": []}
    summary = admin.client.get(f"{API}/research-works/summary")
    assert summary.status_code == 200
    assert body(summary)["views"] == []
    for path in ("/submission-reviews", "/publication-requests", "/analytics/coverage"):
        response = admin.client.get(f"{API}{path}", params={"research_type": "BSC_PROJECT"})
        # Refused, or an empty queue: never a record.
        assert response.status_code == 403 or body(response)["items"] == [], (path, response.text)


def test_coverage_counts_by_semester_and_filters_to_one(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    assert people
    works = [approved_work(app_factory) for _ in range(10)]
    for work_id in works[5:]:
        no_semester(database, work_id)
    coordinator = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    current = current_semester(coordinator.client)

    response = coordinator.client.get(f"{API}/analytics/coverage", params={"dimension": "semester"})
    assert response.status_code == 200, response.text
    buckets = {item["key"]: (item["label"], item["count"]) for item in body(response)["buckets"]}
    assert buckets.pop("none") == ("No semester", 5)
    [(label, count)] = buckets.values()
    assert count == 5 and label.split()[0] in {"Fall", "Spring", "Summer"}

    narrowed = coordinator.client.get(
        f"{API}/analytics/coverage", params={"dimension": "department", "semester": current}
    )
    assert body(narrowed)["applied_filters"]["semester"] == current
    assert body(narrowed)["population_total"] == 5
    drill = coordinator.client.get(
        f"{API}/analytics/coverage/drill-down", params={"dimension": "semester", "bucket": "none"}
    )
    assert drill.status_code == 200, drill.text
    assert {item["research_work_id"] for item in body(drill)["items"]} == set(works[5:])


def test_publication_requests_filter_by_research_type_and_semester(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    from test_publication import add_output, complete, request_publication

    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    owner = Actor(app_factory(), "researcher")
    requested: dict[str, str] = {}
    for research_type in ("BSC_PROJECT", "MASTERS_THESIS"):
        work_id = approved_work(app_factory, research_type=research_type)
        output_id = add_output(owner, work_id)
        complete(database, work_id)
        response = request_publication(owner, output_id)
        assert response.status_code == 201, response.text
        requested[research_type] = str(body(response)["id"])
        if research_type == "MASTERS_THESIS":
            no_semester(database, work_id)
    dean = Actor(app_factory(), "mathematician").act_as("faculty_administrator")

    def queue(**params: str) -> set[str]:
        response = dean.client.get(f"{API}/publication-requests", params=params)
        assert response.status_code == 200, response.text
        return {item["id"] for item in body(response)["items"]}

    assert queue() == set(requested.values())
    assert queue(research_type="MASTERS_THESIS") == {requested["MASTERS_THESIS"]}
    assert queue(semester="none") == {requested["MASTERS_THESIS"]}
    assert queue(semester=current_semester(dean.client)) == {requested["BSC_PROJECT"]}


def test_the_review_queue_filters_by_research_type_and_semester(
    app_factory: AppFactory, database: Engine, submission_store: Any, people: dict[str, UUID]
) -> None:
    from test_submission_reviews import _submitted_case  # pyright: ignore[reportPrivateUsage]

    assert people
    work_id, _version, supervisor = _submitted_case(app_factory, database, submission_store)

    def queue(**params: str) -> list[str]:
        response = supervisor.client.get(f"{API}/submission-reviews", params=params)
        assert response.status_code == 200, response.text
        return [item["research_work"]["id"] for item in body(response)["items"]]

    current = current_semester(supervisor.client)
    assert queue() == [work_id]
    assert queue(research_type="BSC_PROJECT", semester=current) == [work_id]
    assert queue(research_type="MASTERS_THESIS") == []
    assert queue(semester="none") == []
    no_semester(database, work_id)
    assert queue(semester="none") == [work_id]


# --- Backfill -----------------------------------------------------------------------------


def test_the_backfill_assigns_existing_records_by_their_dates(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    assert people
    work_id = UUID(approved_work(app_factory))
    researcher = Actor(app_factory(), "researcher")
    current = UUID(current_semester(researcher.client))
    created = draft(researcher, semester_id=str(current))
    assert created.status_code == 201, created.text
    old_draft = UUID(body(created)["id"])
    with database.begin() as connection:
        connection.execute(update(research_works).values(semester_id=None))
        connection.execute(update(research_proposals).values(semester_id=None))
        # A draft from long before any semester stays as "No semester".
        connection.execute(
            update(research_proposals)
            .where(research_proposals.c.id == old_draft)
            .values(created_at=utc_now().replace(year=2001))
        )

    with database.begin() as connection:
        report = assign(connection, apply=False, now=utc_now())
    assert report == {
        "applied": False,
        "proposals_without_semester": 2,
        "proposals_assigned": 1,
        "works_without_semester": 1,
        "works_assigned": 1,
    }
    with database.connect() as connection:
        assert (
            connection.execute(
                select(research_works.c.semester_id).where(research_works.c.id == work_id)
            ).scalar_one()
            is None
        )

    with database.begin() as connection:
        applied = assign(connection, apply=True, now=utc_now())
    assert applied == report | {"applied": True}
    with database.connect() as connection:
        assert (
            connection.execute(
                select(research_works.c.semester_id).where(research_works.c.id == work_id)
            ).scalar_one()
            == current
        )
        assert (
            connection.execute(
                select(research_proposals.c.semester_id).where(research_proposals.c.id == old_draft)
            ).scalar_one()
            is None
        )
        assert (
            connection.execute(
                text(
                    "SELECT count(*) FROM audit_records"
                    " WHERE action = 'research.semesters_assigned'"
                )
            ).scalar_one()
            == 1
        )
    with database.begin() as connection:
        again = assign(connection, apply=True, now=utc_now())
    assert again["proposals_assigned"] == 0 and again["works_assigned"] == 0
