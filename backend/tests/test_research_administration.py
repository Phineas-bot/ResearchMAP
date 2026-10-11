"""Research Administrators maintain the organization and the taxonomies (RM-095)."""

import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, person
from sqlalchemy import Engine, select, text
from test_historical_import import document, post, ready_batch

from app.documents_submissions.storage import SubmissionFileStore
from app.governance_audit.public import audit_trail
from app.identity.email_sign_in import active_department_choices
from app.organization.public import OrganizationRuleError, update_department, update_faculty
from app.research_knowledge.coverage import _classifications  # pyright: ignore[reportPrivateUsage]
from app.research_knowledge.graph_projection import authoritative_snapshot
from app.research_knowledge.public import active_research_areas, verified_research_areas
from app.research_knowledge.tables import graph_projection_states
from app.research_knowledge.taxonomy import code_for, name_key

pytestmark = pytest.mark.postgres

AREAS = f"{API}/admin/taxonomy/research-areas"
TECHNOLOGIES = f"{API}/admin/taxonomy/technologies"


@pytest.fixture
def curator(app_factory: AppFactory, people: dict[str, UUID]) -> Actor:
    person(app_factory, "archivist", "Ari Archivist", [{"role_code": "research_administrator"}])
    return Actor(app_factory(), "archivist")


@pytest.fixture
def staging(submission_store: SubmissionFileStore) -> SubmissionFileStore:
    return SubmissionFileStore(submission_store.root.parent / "import-staging")


def send(actor: Actor, method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    return actor.client.request(method, url, json=payload, headers=csrf(actor.me))


def actions(database: Engine, resource_id: str) -> list[str]:
    with database.connect() as connection:
        return [record.action for record in audit_trail(connection, resource_id=UUID(resource_id))]


# --- Organization -------------------------------------------------------------------------


def test_research_administrators_maintain_faculties_departments_and_periods(
    curator: Actor, database: Engine
) -> None:
    faculty = send(curator, "POST", f"{API}/admin/faculties", {"code": "ENG", "name": "Engin"})
    assert faculty.status_code == 201, faculty.text
    faculty_id = body(faculty)["id"]
    duplicate = send(curator, "POST", f"{API}/admin/faculties", {"code": "ENG", "name": "X"})
    assert duplicate.status_code == 409

    renamed = send(curator, "PATCH", f"{API}/admin/faculties/{faculty_id}", {"name": "Engineering"})
    assert renamed.status_code == 200
    assert body(renamed) == {
        "id": faculty_id,
        "code": "ENG",
        "name": "Engineering",
        "status": "active",
    }

    department = send(
        curator,
        "POST",
        f"{API}/admin/departments",
        {"code": "EE", "name": "Electrical", "faculty_id": faculty_id},
    )
    assert department.status_code == 201, department.text
    department_id = body(department)["id"]

    # A faculty keeps its active departments: deactivate them first (decision D3).
    refused = send(curator, "PATCH", f"{API}/admin/faculties/{faculty_id}", {"status": "inactive"})
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "faculty_has_active_departments"
    assert (
        send(
            curator, "PATCH", f"{API}/admin/departments/{department_id}", {"status": "inactive"}
        ).status_code
        == 200
    )
    assert (
        send(
            curator, "PATCH", f"{API}/admin/faculties/{faculty_id}", {"status": "inactive"}
        ).status_code
        == 200
    )
    reactivated = send(
        curator, "PATCH", f"{API}/admin/departments/{department_id}", {"status": "active"}
    )
    assert reactivated.status_code == 409
    assert reactivated.json()["error"]["code"] == "faculty_inactive"
    assert (
        send(curator, "PATCH", f"{API}/admin/faculties/{uuid4()}", {"name": "N"}).status_code == 404
    )

    period = send(
        curator,
        "POST",
        f"{API}/admin/academic-periods",
        {"code": "2027-28", "name": "2027/28", "starts_on": "2027-09-01", "ends_on": "2028-08-31"},
    )
    assert period.status_code == 201, period.text
    period_renamed = send(
        curator,
        "PATCH",
        f"{API}/admin/academic-periods/{body(period)['id']}",
        {"name": "Academic year 2027/28"},
    )
    assert body(period_renamed)["name"] == "Academic year 2027/28"

    assert actions(database, faculty_id) == [
        "organization.faculty_created",
        "organization.faculty_updated",
        "organization.faculty_updated",
    ]
    assert actions(database, department_id) == [
        "organization.department_created",
        "organization.department_updated",
    ]
    with database.connect() as connection:
        update = next(
            record
            for record in audit_trail(connection, resource_id=UUID(faculty_id))
            if record.action == "organization.faculty_updated"
        )
    assert update.details == {"before": {"name": "Engin"}, "after": {"name": "Engineering"}}


ADMINISTRATION = [
    ("POST", "/admin/faculties", {"code": "ENG", "name": "Engineering"}),
    ("PATCH", f"/admin/faculties/{uuid4()}", {"name": "N"}),
    ("POST", "/admin/departments", {"code": "EE", "name": "EE", "faculty_id": str(uuid4())}),
    ("PATCH", f"/admin/departments/{uuid4()}", {"status": "inactive"}),
    (
        "POST",
        "/admin/academic-periods",
        {"code": "P", "name": "P", "starts_on": "2026-01-01", "ends_on": "2026-06-30"},
    ),
    ("PATCH", f"/admin/academic-periods/{uuid4()}", {"name": "P"}),
    (
        "POST",
        "/admin/semesters",
        {
            "academic_period_id": str(uuid4()),
            "term": "FALL",
            "starts_on": "2026-09-01",
            "ends_on": "2026-12-20",
        },
    ),
    ("PATCH", f"/admin/semesters/{uuid4()}", {"status": "inactive"}),
    ("GET", "/admin/taxonomy/research-areas", None),
    ("POST", "/admin/taxonomy/research-areas", {"name": "Building energy"}),
    ("PATCH", f"/admin/taxonomy/technologies/{uuid4()}", {"active": False}),
]


@pytest.mark.parametrize(("method", "path", "payload"), ADMINISTRATION)
@pytest.mark.parametrize("actor", ["researcher", "coordinator", "admin"])
def test_other_roles_cannot_administer_the_organization_or_taxonomies(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    actor: str,
    method: str,
    path: str,
    payload: dict[str, Any] | None,
) -> None:
    """System administrators manage accounts only since RM-095."""
    with database.connect() as connection:
        before = connection.execute(text("SELECT count(*) FROM faculties")).scalar_one()
    outsider = Actor(app_factory(), actor)

    response = send(outsider, method, API + path, payload)

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    with database.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM faculties")).scalar_one() == before


def test_a_deactivated_department_takes_no_new_roles_sign_ups_or_imports(
    app_factory: AppFactory, curator: Actor, database: Engine, people: dict[str, UUID]
) -> None:
    departments = {
        item["code"]: item["id"] for item in body(curator.client.get(f"{API}/departments"))["items"]
    }
    cs = departments["CS"]
    assert (
        send(curator, "PATCH", f"{API}/admin/departments/{cs}", {"status": "inactive"}).status_code
        == 200
    )

    admin = Actor(app_factory(), "admin")
    granted = send(
        admin,
        "POST",
        f"{API}/admin/users/{people['mathematician']}/role-assignments",
        {"role_code": "supervisor", "department_id": cs},
    )
    assert granted.status_code == 422
    with database.connect() as connection:
        assert cs not in {str(item.id) for item in active_department_choices(connection)}
    staged = curator.client.post(
        f"{API}/import-batches",
        json={
            "department_id": cs,
            "label": "Closed department",
            "manifest": {"schema": "researchmap-import-v1", "records": []},
        },
        headers=csrf(curator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert staged.status_code == 422, staged.text


def test_a_department_reactivation_holds_off_its_faculty_deactivation(
    curator: Actor, database: Engine
) -> None:
    """Both sides read the faculty under a lock, so neither can miss the other (D3)."""
    faculty_id = body(
        send(curator, "POST", f"{API}/admin/faculties", {"code": "LAW", "name": "Law"})
    )["id"]
    department_id = body(
        send(
            curator,
            "POST",
            f"{API}/admin/departments",
            {"code": "PUB", "name": "Public law", "faculty_id": faculty_id},
        )
    )["id"]
    url = f"{API}/admin/departments/{department_id}"
    assert send(curator, "PATCH", url, {"status": "inactive"}).status_code == 200

    def deactivate_faculty() -> object:
        with database.begin() as connection:
            connection.execute(text("SET LOCAL lock_timeout = '10s'"))
            return update_faculty(connection, UUID(faculty_id), name=None, status="inactive")

    with database.connect() as reactivation, ThreadPoolExecutor(max_workers=1) as pool:
        with reactivation.begin():
            update_department(reactivation, UUID(department_id), name=None, status="active")
            pending = pool.submit(deactivate_faculty)
            # The deactivation must wait for the reactivation's lock on the faculty.
            deadline = time.monotonic() + 10
            with database.connect() as observer:
                while not observer.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity "
                        "WHERE wait_event_type = 'Lock' AND datname = current_database()"
                    )
                ).scalar_one():
                    assert not pending.done(), "the faculty was deactivated without waiting"
                    assert time.monotonic() < deadline, "the deactivation never waited"
                    time.sleep(0.05)
        with pytest.raises(OrganizationRuleError) as refused:
            pending.result(timeout=10)

    assert refused.value.code == "faculty_has_active_departments"
    with database.connect() as connection:
        assert (
            connection.execute(
                text("SELECT status FROM faculties WHERE id = :id"), {"id": faculty_id}
            ).scalar_one()
            == "active"
        )


# --- Taxonomies ---------------------------------------------------------------------------


def test_codes_come_from_names() -> None:
    assert code_for("Building energy") == "BUILDING-ENERGY"
    assert code_for("Énergie & bâtiments") == "ENERGIE-BATIMENTS"
    # Too short to stand alone once symbols are dropped.
    assert code_for("C++") == "TERM"
    assert code_for("机器学习") == "TERM"


def test_names_are_unique_under_the_import_matching_key(curator: Actor, database: Engine) -> None:
    """Import matches labels with spaces collapsed and case folded; so do names."""
    assert name_key("  Straße   Lighting ") == name_key("STRASSE lighting") == "strasse lighting"
    with database.begin() as connection:
        # A term from before RM-095, stored with irregular spacing.
        connection.execute(
            text(
                "INSERT INTO technologies (id, code, name, active, created_at) "
                "VALUES (:id, 'LEGACY-LORA', 'LoRa  WAN', true, now())"
            ),
            {"id": uuid4()},
        )

    spaced = send(curator, "POST", TECHNOLOGIES, {"name": "lora wan"})
    assert spaced.status_code == 409
    street = send(curator, "POST", AREAS, {"name": "Straße lighting"})
    assert street.status_code == 201
    folded = send(curator, "POST", AREAS, {"name": "STRASSE LIGHTING"})
    assert folded.status_code == 409
    assert folded.json()["error"]["code"] == "term_name_in_use"
    # Renaming a term to another spelling of its own name is allowed.
    respelled = send(
        curator, "PATCH", f"{AREAS}/{body(street)['id']}", {"name": "Strasse lighting"}
    )
    assert body(respelled)["name"] == "Strasse lighting"


def test_terms_are_curated_with_unique_names_and_audit(curator: Actor, database: Engine) -> None:
    created = send(curator, "POST", AREAS, {"name": "  Building   energy "})
    assert created.status_code == 201, created.text
    area = body(created)
    assert (area["code"], area["name"], area["active"], area["verified_works"]) == (
        "BUILDING-ENERGY",
        "Building energy",
        True,
        0,
    )
    clash = send(curator, "POST", AREAS, {"name": "building ENERGY"})
    assert clash.status_code == 409
    assert clash.json()["error"]["code"] == "term_name_in_use"
    same_code = send(curator, "POST", AREAS, {"name": "Building-energy"})
    assert body(same_code)["code"] == "BUILDING-ENERGY-2"
    assert send(curator, "POST", AREAS, {"name": "x"}).status_code == 422

    renamed = send(curator, "PATCH", f"{AREAS}/{area['id']}", {"name": "Building energy use"})
    assert body(renamed)["code"] == "BUILDING-ENERGY"
    rename_clash = send(curator, "PATCH", f"{AREAS}/{area['id']}", {"name": "BUILDING-ENERGY"})
    assert rename_clash.status_code == 409
    deactivated = send(curator, "PATCH", f"{AREAS}/{area['id']}", {"active": False})
    assert body(deactivated)["active"] is False
    assert send(curator, "PATCH", f"{AREAS}/{uuid4()}", {"active": False}).status_code == 404

    technology = send(curator, "POST", TECHNOLOGIES, {"name": "LoRaWAN"})
    assert technology.status_code == 201
    listed = body(curator.client.get(TECHNOLOGIES))["items"]
    assert [item["name"] for item in listed] == ["LoRaWAN"]
    assert {item["name"] for item in body(curator.client.get(AREAS))["items"]} == {
        "Building energy use",
        "Building-energy",
    }

    assert actions(database, area["id"]) == [
        "taxonomy.term_created",
        "taxonomy.term_updated",
        "taxonomy.term_updated",
    ]
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(area["id"]))
    assert trail[1].details == {
        "before": {"name": "Building energy"},
        "after": {"name": "Building energy use"},
    }
    assert trail[2].details == {"before": {"active": True}, "after": {"active": False}}


def test_areas_from_the_screen_drive_imports_and_deactivation_keeps_history(
    app_factory: AppFactory,
    curator: Actor,
    database: Engine,
    staging: SubmissionFileStore,
    people: dict[str, UUID],
) -> None:
    created = send(curator, "POST", AREAS, {"name": "Building energy"})
    area_id = body(created)["id"]
    departments = {
        item["code"]: item["id"] for item in body(curator.client.get(f"{API}/departments"))["items"]
    }
    approver = Actor(app_factory(), "coordinator").act_as("department_coordinator", "CS")

    # No SQL: the area made on the screen resolves the manifest's "Building energy".
    batch = ready_batch(
        curator, approver, database, staging, departments["CS"], {"H-1": document("Heating")}
    )
    committed = post(curator, f"/import-batches/{batch['id']}/commit")
    assert committed.status_code in {200, 201}, committed.text
    with database.connect() as connection:
        work_id = connection.execute(
            text("SELECT id FROM research_works WHERE origin = 'IMPORT'")
        ).scalar_one()
        assert [area.name for area in verified_research_areas(connection, work_id)] == [
            "Building energy"
        ]
        digest = connection.execute(
            select(graph_projection_states.c.desired_digest).where(
                graph_projection_states.c.research_work_id == work_id
            )
        ).scalar_one_or_none()

    # A rename changes the graph, so the work is queued for re-projection.
    send(curator, "PATCH", f"{AREAS}/{area_id}", {"name": "Building energy use"})
    with database.connect() as connection:
        snapshot = authoritative_snapshot(connection, work_id)
        queued = connection.execute(
            select(graph_projection_states.c.desired_digest).where(
                graph_projection_states.c.research_work_id == work_id
            )
        ).scalar_one()
    assert snapshot is not None and queued == snapshot.digest and queued != digest
    assert body(curator.client.get(AREAS))["items"][0]["verified_works"] == 1

    # Deactivation stops new selection but keeps the work's history (decision D1).
    send(curator, "PATCH", f"{AREAS}/{area_id}", {"active": False})
    with database.connect() as connection:
        assert area_id not in {str(area.id) for area in active_research_areas(connection)}
        assert verified_research_areas(connection, work_id) == ()
        snapshot = authoritative_snapshot(connection, work_id)
        coverage = _classifications(connection, (work_id,), association="area")
    assert snapshot is not None
    assert any(
        node.label == "ResearchArea" and str(node.pg_id) == area_id for node in snapshot.nodes
    )
    assert [item.name for item in coverage[work_id]] == ["Building energy use"]
