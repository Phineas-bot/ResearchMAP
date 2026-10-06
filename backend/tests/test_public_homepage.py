"""The public homepage's data: faculty counts and filters from the projection (RM-097)."""

from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, approved_work
from sqlalchemy import Engine
from test_public_portal import dean, public_get, published
from test_publication import add_output, complete, request_publication

from app.identity.public import utc_now

pytestmark = pytest.mark.postgres

SCIENCE = "Faculty of Science"
CS = "Computer Science"


def test_faculty_counts_and_filters_come_from_published_records(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    reviewer = dean(app_factory, database, people)
    for title in ("Campus occupancy dataset", "Library footfall survey"):
        published(app_factory, database, people, reviewer=reviewer, title=title)
    # Published with its department but without its faculty.
    published(
        app_factory,
        database,
        people,
        reviewer=reviewer,
        title="Laboratory energy audit",
        metadata_fields=["TITLE", "DEPARTMENT"],
        public_summary=None,
    )

    counts = public_get(app_factory, "/faculties")
    assert counts.status_code == 200, counts.text
    assert counts.headers["Cache-Control"] == "no-store"
    assert body(counts) == {
        "faculties": [{"name": SCIENCE, "count": 2, "departments": [{"name": CS, "count": 2}]}],
        "other_departments": [{"name": CS, "count": 1}],
    }

    by_faculty = body(public_get(app_factory, f"/research?faculty={SCIENCE}"))
    assert by_faculty["total"] == 2
    assert {item["faculty"] for item in by_faculty["items"]} == {SCIENCE}
    assert body(public_get(app_factory, f"/research?department={CS}"))["total"] == 3
    # "Other departments" links only to records published without their faculty, so the
    # result matches the count shown beside it.
    other = body(public_get(app_factory, f"/research?department={CS}&without_faculty=true"))
    assert other["total"] == 1
    assert [item["title"] for item in other["items"]] == ["Laboratory energy audit"]
    assert all(item["faculty"] is None for item in other["items"])
    both = f"/research?faculty={SCIENCE}&department={CS}"
    assert body(public_get(app_factory, both))["total"] == 2
    # Exact values only: a partial name matches nothing.
    assert body(public_get(app_factory, "/research?faculty=Science"))["total"] == 0
    long = "x" * 201
    assert public_get(app_factory, f"/research?faculty={long}").status_code == 422


def test_hidden_research_never_reaches_the_homepage_data(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    reviewer = dean(app_factory, database, people)
    visible = published(app_factory, database, people, reviewer=reviewer, title="Visible study")

    # Requested but never approved.
    owner = Actor(app_factory(), "researcher")
    pending_work = approved_work(app_factory)
    pending_output = add_output(owner, pending_work, title="Pending internal study")
    complete(database, pending_work)
    assert request_publication(owner, pending_output).status_code == 201

    # Approved, but hidden by an embargo on all content.
    until = (utc_now() + timedelta(days=30)).replace(microsecond=0)
    published(
        app_factory,
        database,
        people,
        reviewer=reviewer,
        title="Embargoed study",
        embargo={"scope": "ALL_CONTENT", "until": until.isoformat()},
    )

    # Approved, then withdrawn.
    withdrawn = published(app_factory, database, people, reviewer=reviewer, title="Withdrawn")
    response = reviewer.client.post(
        f"{API}/publication-records/{withdrawn['record']['id']}/withdrawals",
        json={"rationale": "The rights holder revoked permission for public release."},
        headers=csrf(reviewer.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text

    counts = public_get(app_factory, "/faculties")
    assert body(counts)["faculties"] == [
        {"name": SCIENCE, "count": 1, "departments": [{"name": CS, "count": 1}]}
    ]
    filtered: dict[str, Any] = body(public_get(app_factory, f"/research?faculty={SCIENCE}"))
    assert [item["identifier"] for item in filtered["items"]] == [
        visible["record"]["public_identifier"]
    ]
    recent = body(public_get(app_factory, "/research?page_size=6"))
    assert recent["total"] == 1
    assert body(public_get(app_factory, "/research-areas"))["items"] == []

    # Nothing internal travels in any homepage response.
    combined = counts.text + str(filtered) + str(recent)
    for secret in (
        "Pending internal study",
        "Embargoed study",
        "Withdrawn",
        visible["work_id"],
        visible["output_id"],
        visible["request"]["id"],
        visible["record"]["id"],
        "researcher@researchmap.test",
    ):
        assert secret not in combined
