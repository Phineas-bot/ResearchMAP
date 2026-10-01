"""Authorization-first reconciled research coverage (RM-060)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import pytest
from api_support import API, body
from conftest import AppFactory
from research_support import Actor, approved_work, department_of, grant, science
from sqlalchemy import Engine, update

from app.research_knowledge.tables import (
    research_areas,
    research_work_areas,
    research_work_technologies,
    technologies,
)
from app.research_lifecycle.tables import research_works

pytestmark = pytest.mark.postgres


def _works(app_factory: AppFactory, count: int, *, owner: str, department: str) -> list[str]:
    return [approved_work(app_factory, owner=owner, department=department) for _ in range(count)]


def _observable(page: dict[str, object]) -> dict[str, object]:
    return {
        "population_total": page["population_total"],
        "buckets": page["buckets"],
        "filter_options": page["filter_options"],
    }


def test_hidden_department_cannot_change_coverage_or_drill_down(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    assert database and people
    visible_ids = _works(app_factory, 5, owner="researcher", department="CS")
    viewer = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")
    path = f"{API}/analytics/coverage?dimension=department"

    before_response = viewer.client.get(path)
    assert before_response.status_code == 200, before_response.text
    before = body(before_response)
    assert before["metric"]["id"] == "research_work_count_v1"
    assert before["metric"]["source"] == "POSTGRESQL"
    assert before["visibility"] == "AUTHORIZED_GOVERNANCE_SCOPE_ONLY"
    assert before["population_total"] == 5
    assert before["buckets"] == [
        {
            "key": before["buckets"][0]["key"],
            "label": "Computer Science",
            "count": 5,
            "suppression": "VISIBLE",
            "drill_down_available": True,
        }
    ]

    mathematician = Actor(app_factory(), "mathematician")
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(mathematician),
    )
    hidden_ids = _works(app_factory, 8, owner="mathematician", department="MATH")
    after_response = viewer.client.get(path)
    assert after_response.status_code == 200, after_response.text
    after = body(after_response)
    assert _observable(after) == _observable(before)
    assert all(hidden_id not in after_response.text for hidden_id in hidden_ids)

    bucket_key = before["buckets"][0]["key"]
    drill = viewer.client.get(
        f"{API}/analytics/coverage/drill-down?dimension=department&bucket={bucket_key}"
    )
    assert drill.status_code == 200, drill.text
    page = body(drill)
    assert page["total"] == 5
    assert {item["research_work_id"] for item in page["items"]} == set(visible_ids)
    assert all(hidden_id not in drill.text for hidden_id in hidden_ids)


def test_sparse_and_complementary_buckets_expose_no_counts_or_records(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    assert database and people
    _works(app_factory, 4, owner="researcher", department="CS")
    for _ in range(6):
        approved_work(
            app_factory,
            owner="researcher",
            department="CS",
            research_type="MASTERS_THESIS",
        )
    viewer = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")

    response = viewer.client.get(f"{API}/analytics/coverage?dimension=research_type")

    assert response.status_code == 200, response.text
    page = body(response)
    assert page["population_total"] is None
    assert page["suppression_policy"]["id"] == "coverage-suppression-v1"
    assert {(item["label"], item["suppression"], item["count"]) for item in page["buckets"]} == {
        ("BSc project", "PRIMARY", None),
        ("Master's thesis", "SECONDARY", None),
    }
    assert all(not item["drill_down_available"] for item in page["buckets"])

    for item in page["buckets"]:
        drill = viewer.client.get(
            f"{API}/analytics/coverage/drill-down?dimension=research_type&bucket={item['key']}"
        )
        assert drill.status_code == 403
        assert body(drill)["error"]["code"] == "coverage_slice_suppressed"


def test_non_governance_roles_cannot_read_coverage(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    assert database and people
    _works(app_factory, 5, owner="researcher", department="CS")

    for viewer in (Actor(app_factory(), "researcher"), Actor(app_factory(), "admin")):
        response = viewer.client.get(f"{API}/analytics/coverage?dimension=department")
        assert response.status_code == 403
        assert body(response)["error"]["code"] == "coverage_role_required"


def test_verified_classifications_filter_and_reconcile_without_double_counting(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    work_ids = [
        UUID(value) for value in _works(app_factory, 5, owner="researcher", department="CS")
    ]
    area_id, technology_id, second_technology_id, unverified_id = uuid4(), uuid4(), uuid4(), uuid4()
    now = datetime(2026, 10, 1, 12, tzinfo=UTC)
    with database.begin() as connection:
        connection.execute(
            research_areas.insert().values(
                id=area_id,
                code="RESILIENT-SYSTEMS",
                name="Resilient systems",
                active=True,
                created_at=now,
            )
        )
        connection.execute(
            technologies.insert(),
            [
                {
                    "id": technology_id,
                    "code": "POSTGRESQL",
                    "name": "PostgreSQL",
                    "active": True,
                    "created_at": now,
                },
                {
                    "id": second_technology_id,
                    "code": "PYTHON",
                    "name": "Python",
                    "active": True,
                    "created_at": now,
                },
                {
                    "id": unverified_id,
                    "code": "UNVERIFIED-TOOL",
                    "name": "Unverified tool",
                    "active": True,
                    "created_at": now,
                },
            ],
        )
        for work_id in work_ids:
            connection.execute(
                research_work_areas.insert().values(
                    id=uuid4(),
                    research_work_id=work_id,
                    research_area_id=area_id,
                    source_type="MANUAL_VALIDATION",
                    source_record_id=work_id,
                    validation_state="VERIFIED",
                    validated_by=people["coordinator"],
                    validated_at=now,
                    created_at=now,
                )
            )
            for technology_value in (technology_id, second_technology_id):
                connection.execute(
                    research_work_technologies.insert().values(
                        id=uuid4(),
                        research_work_id=work_id,
                        technology_id=technology_value,
                        source_type="MANUAL_VALIDATION",
                        source_record_id=work_id,
                        validation_state="VERIFIED",
                        validated_by=people["coordinator"],
                        validated_at=now,
                        created_at=now,
                    )
                )
            connection.execute(
                research_work_technologies.insert().values(
                    id=uuid4(),
                    research_work_id=work_id,
                    technology_id=unverified_id,
                    source_type="METADATA_SUGGESTION",
                    source_record_id=work_id,
                    validation_state="UNVERIFIED",
                    created_at=now,
                )
            )
    viewer = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")

    response = viewer.client.get(
        f"{API}/analytics/coverage?dimension=technology&research_area={area_id}"
    )

    assert response.status_code == 200, response.text
    page = body(response)
    assert page["population_total"] == 5
    assert {(item["label"], item["count"]) for item in page["buckets"]} == {
        ("PostgreSQL", 5),
        ("Python", 5),
    }
    assert "Unverified tool" not in response.text
    assert sum(item["count"] for item in page["buckets"]) == 10

    drill = viewer.client.get(
        f"{API}/analytics/coverage/drill-down?dimension=technology"
        f"&bucket={technology_id}&research_area={area_id}"
    )
    assert drill.status_code == 200, drill.text
    assert body(drill)["total"] == page["population_total"]
    assert {item["research_work_id"] for item in body(drill)["items"]} == {
        str(work_id) for work_id in work_ids
    }

    publication = viewer.client.get(f"{API}/analytics/coverage?dimension=publication_status")
    assert publication.status_code == 200, publication.text
    assert body(publication)["buckets"][0]["key"] == "INTERNAL_ONLY"
    assert body(publication)["buckets"][0]["count"] == 5


def test_faculty_and_research_administrator_scopes_follow_existing_visibility(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    cs_ids = _works(app_factory, 5, owner="researcher", department="CS")
    mathematician = Actor(app_factory(), "mathematician")
    grant(
        app_factory,
        people["coordinator"],
        "department_coordinator",
        department_id=department_of(mathematician),
    )
    math_ids = _works(app_factory, 5, owner="mathematician", department="MATH")
    grant(
        app_factory,
        people["coordinator"],
        "faculty_administrator",
        faculty_id=science(database),
    )
    dean = Actor(app_factory(), "coordinator").act_as("faculty_administrator")

    faculty_response = dean.client.get(f"{API}/analytics/coverage?dimension=department")

    assert faculty_response.status_code == 200, faculty_response.text
    faculty = body(faculty_response)
    assert faculty["population_total"] == 10
    assert {(item["label"], item["count"]) for item in faculty["buckets"]} == {
        ("Computer Science", 5),
        ("Mathematics", 5),
    }

    with database.begin() as connection:
        connection.execute(
            update(research_works)
            .where(research_works.c.id.in_([UUID(value) for value in math_ids]))
            .values(status="completed")
        )
    grant(app_factory, people["coordinator"], "research_administrator")
    archivist = Actor(app_factory(), "coordinator").act_as("research_administrator")

    institution_response = archivist.client.get(f"{API}/analytics/coverage?dimension=department")

    assert institution_response.status_code == 200, institution_response.text
    institution = body(institution_response)
    assert institution["population_total"] == 5
    assert institution["buckets"][0]["label"] == "Mathematics"
    assert institution["buckets"][0]["count"] == 5
    assert all(work_id not in institution_response.text for work_id in cs_ids)
