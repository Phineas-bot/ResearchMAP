from collections.abc import Iterator
from datetime import timedelta
from typing import Any, cast
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text, update
from sqlalchemy.exc import DBAPIError

from app.governance_audit.public import audit_trail
from app.identity.cli import bootstrap_admin, seed_demo
from app.identity.policy import ROLE_DEFINITIONS
from app.identity.public import CSRF_HEADER, SESSION_COOKIE, utc_now
from app.identity.tables import auth_sessions, roles, user_roles, users
from app.main import create_app
from app.system.devtools import GuardRefused
from app.system.readiness import ReadinessService

pytestmark = pytest.mark.postgres

PASSWORD = "correct-horse-battery"
API = "/api/v1"


@pytest.fixture
def people(database: Engine) -> dict[str, UUID]:
    with database.begin() as connection:
        seed_demo(connection, password=PASSWORD, now=utc_now())
    with database.connect() as connection:
        rows = connection.execute(select(users.c.email, users.c.id)).all()
    return {email.split("@")[0]: user_id for email, user_id in rows}


@pytest.fixture
def app_factory(database: Engine) -> Iterator[Any]:
    clients: list[TestClient] = []

    def make() -> TestClient:
        client = TestClient(
            create_app(readiness_service=ReadinessService(checkers=[]), database_engine=database)
        )
        clients.append(client)
        return client

    yield make
    for client in clients:
        client.close()


@pytest.fixture
def client(app_factory: Any) -> TestClient:
    return app_factory()


def sign_in(client: TestClient, name: str, password: str = PASSWORD) -> dict[str, Any]:
    response = client.post(
        f"{API}/auth/sign-in",
        json={"email": f"{name}@researchmap.test", "password": password},
    )
    assert response.status_code == 200, response.text
    return response.json()


def body(response: Any) -> dict[str, Any]:
    return cast(dict[str, Any], response.json())


def csrf(me: dict[str, Any]) -> dict[str, str]:
    return {CSRF_HEADER: me["csrf_token"]}


def error_without_request_id(response: Any) -> dict[str, Any]:
    body = response.json()["error"]
    body.pop("request_id")
    return body


def role_assignment(me: dict[str, Any], role_code: str) -> str:
    return next(role["assignment_id"] for role in me["roles"] if role["role_code"] == role_code)


# --- Authentication -----------------------------------------------------------------


def test_active_user_obtains_only_their_identity_roles_and_scope(
    client: TestClient, people: dict[str, UUID]
) -> None:
    response = client.post(
        f"{API}/auth/sign-in",
        json={"email": "Researcher@ResearchMAP.test ", "password": PASSWORD},
    )

    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert f"{SESSION_COOKIE}=" in cookie
    assert "httponly" in cookie and "samesite=lax" in cookie and "path=/api" in cookie
    me = client.get(f"{API}/me").json()
    assert me["user"] == {
        "id": str(people["researcher"]),
        "email": "researcher@researchmap.test",
        "display_name": "Rui Researcher",
    }
    assert [role["role_code"] for role in me["roles"]] == ["researcher", "supervisor"]
    assert {role["scope"]["department"]["code"] for role in me["roles"]} == {"CS"}
    assert me["active_role"]["role_code"] == "researcher"
    assert me["capabilities"] == ["workspace.research"]
    assert me["researcher_profile"]["department"]["code"] == "CS"
    serialized = response.text + client.get(f"{API}/me").text
    assert "password_hash" not in serialized and "$argon2" not in serialized


@pytest.mark.parametrize(
    ("email", "password"),
    [
        ("researcher@researchmap.test", "wrong-password-123"),
        ("nobody@researchmap.test", PASSWORD),
        ("inactive@researchmap.test", PASSWORD),
    ],
    ids=["wrong-password", "unknown-user", "inactive-user"],
)
def test_failed_sign_ins_are_indistinguishable(
    client: TestClient, people: dict[str, UUID], email: str, password: str
) -> None:
    response = client.post(f"{API}/auth/sign-in", json={"email": email, "password": password})

    assert response.status_code == 401
    assert error_without_request_id(response) == {
        "code": "invalid_credentials",
        "message": "The email or password is incorrect.",
        "details": {},
    }
    assert SESSION_COOKIE not in response.headers.get("set-cookie", "")


def test_repeated_failures_lock_the_account_without_revealing_it(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    for _ in range(5):
        client.post(
            f"{API}/auth/sign-in",
            json={"email": "researcher@researchmap.test", "password": "wrong-password-123"},
        )

    locked = client.post(
        f"{API}/auth/sign-in",
        json={"email": "researcher@researchmap.test", "password": PASSWORD},
    )

    assert locked.status_code == 401
    assert locked.json()["error"]["code"] == "invalid_credentials"
    with database.connect() as connection:
        actions = [
            record.action for record in audit_trail(connection, resource_id=people["researcher"])
        ]
    assert "identity.sign_in_locked" in actions


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", "/me"),
        ("PUT", "/me/active-role"),
        ("GET", "/users/00000000-0000-0000-0000-000000000000"),
        ("GET", "/faculties"),
        ("GET", "/admin/users"),
        ("POST", "/admin/users"),
    ],
)
def test_unauthenticated_requests_are_rejected(
    client: TestClient, people: dict[str, UUID], method: str, path: str
) -> None:
    response = client.request(method, f"{API}{path}", json={})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"


def test_forged_session_cookie_is_rejected(client: TestClient, people: dict[str, UUID]) -> None:
    client.cookies.set(SESSION_COOKIE, "forged-token", path="/api")

    assert client.get(f"{API}/me").status_code == 401


@pytest.mark.parametrize("limit", ["idle_expires_at", "absolute_expires_at"])
def test_sessions_expire_after_idle_and_absolute_limits(
    client: TestClient, database: Engine, people: dict[str, UUID], limit: str
) -> None:
    sign_in(client, "researcher")
    with database.begin() as connection:
        connection.execute(update(auth_sessions).values({limit: utc_now() - timedelta(seconds=1)}))

    assert client.get(f"{API}/me").status_code == 401


def test_sign_out_requires_csrf_and_revokes_the_session(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    token = client.cookies.get(SESSION_COOKIE)

    missing_csrf = client.post(f"{API}/auth/sign-out")
    assert missing_csrf.status_code == 403
    assert missing_csrf.json()["error"]["code"] == "csrf_failed"

    assert client.post(f"{API}/auth/sign-out", headers=csrf(me)).status_code == 204
    assert token is not None
    client.cookies.set(SESSION_COOKIE, token, path="/api")
    assert client.get(f"{API}/me").status_code == 401


def test_deactivation_ends_existing_sessions_immediately(
    app_factory: Any, people: dict[str, UUID]
) -> None:
    researcher, administrator = app_factory(), app_factory()
    sign_in(researcher, "researcher")
    admin_me = sign_in(administrator, "admin")

    response = administrator.patch(
        f"{API}/admin/users/{people['researcher']}",
        json={"status": "inactive"},
        headers=csrf(admin_me),
    )

    assert response.status_code == 200
    assert researcher.get(f"{API}/me").status_code == 401


# --- Scoped authorization ------------------------------------------------------------


def test_profile_reads_are_limited_to_scope_without_leaking_records(
    app_factory: Any, people: dict[str, UUID]
) -> None:
    coordinator, researcher, administrator = app_factory(), app_factory(), app_factory()
    sign_in(coordinator, "coordinator")
    sign_in(researcher, "researcher")
    sign_in(administrator, "admin")
    missing = coordinator.get(f"{API}/users/{uuid4()}")

    assert coordinator.get(f"{API}/users/{people['researcher']}").status_code == 200
    out_of_scope = coordinator.get(f"{API}/users/{people['mathematician']}")
    assert out_of_scope.status_code == 404
    assert error_without_request_id(out_of_scope) == error_without_request_id(missing)
    assert "Mia" not in out_of_scope.text
    assert researcher.get(f"{API}/users/{people['mathematician']}").status_code == 404
    assert researcher.get(f"{API}/users/{people['researcher']}").status_code == 200
    assert administrator.get(f"{API}/users/{people['mathematician']}").status_code == 200


def test_multi_role_user_can_switch_only_to_their_own_valid_roles(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "researcher")
    supervisor = role_assignment(me, "supervisor")

    switched = client.put(
        f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me)
    )
    assert switched.status_code == 200
    assert switched.json()["capabilities"] == ["workspace.supervision"]

    with database.connect() as connection:
        someone_elses = connection.execute(
            select(user_roles.c.id).where(user_roles.c.user_id == people["coordinator"])
        ).scalar_one()
    foreign = client.put(
        f"{API}/me/active-role", json={"assignment_id": str(someone_elses)}, headers=csrf(me)
    )
    unknown = client.put(
        f"{API}/me/active-role", json={"assignment_id": str(uuid4())}, headers=csrf(me)
    )
    assert foreign.status_code == unknown.status_code == 403
    assert error_without_request_id(foreign) == error_without_request_id(unknown)
    assert client.get(f"{API}/me").json()["active_role"]["role_code"] == "supervisor"


def test_revoked_and_expired_roles_cannot_be_exercised(
    app_factory: Any, people: dict[str, UUID]
) -> None:
    researcher, administrator = app_factory(), app_factory()
    me = sign_in(researcher, "researcher")
    admin_me = sign_in(administrator, "admin")
    supervisor = role_assignment(me, "supervisor")
    researcher.put(f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me))

    revoked = administrator.delete(
        f"{API}/admin/users/{people['researcher']}/role-assignments/{supervisor}",
        headers=csrf(admin_me),
    )
    assert revoked.status_code == 204
    after = researcher.get(f"{API}/me").json()
    assert after["active_role"] is None
    assert after["capabilities"] == []
    assert [role["role_code"] for role in after["roles"]] == ["researcher"]
    retry = researcher.put(
        f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me)
    )
    assert retry.status_code == 403

    cs = after["roles"][0]["scope"]["department"]["id"]
    expired = administrator.post(
        f"{API}/admin/users/{people['researcher']}/role-assignments",
        json={
            "role_code": "reviewer",
            "department_id": cs,
            "starts_at": (utc_now() - timedelta(days=2)).isoformat(),
            "ends_at": (utc_now() - timedelta(days=1)).isoformat(),
        },
        headers=csrf(admin_me),
    )
    assert expired.status_code == 201
    assert "reviewer" not in [
        role["role_code"] for role in researcher.get(f"{API}/me").json()["roles"]
    ]


# --- Identity administration ---------------------------------------------------------

ADMIN_REQUESTS = [
    ("GET", "/admin/users", None),
    (
        "POST",
        "/admin/users",
        {"email": "x@researchmap.test", "display_name": "X", "temporary_password": PASSWORD},
    ),
    ("PATCH", "/admin/users/{target}", {"status": "inactive"}),
    ("POST", "/admin/users/{target}/password", {"temporary_password": PASSWORD}),
    ("POST", "/admin/users/{target}/role-assignments", {"role_code": "system_administrator"}),
    ("DELETE", "/admin/users/{target}/role-assignments/{assignment}", None),
    (
        "PUT",
        "/admin/users/{target}/researcher-profile",
        {"department_id": str(uuid4()), "researcher_type": "bsc_student"},
    ),
    ("POST", "/admin/faculties", {"code": "ENG", "name": "Engineering"}),
    ("POST", "/admin/departments", {"code": "EE", "name": "EE", "faculty_id": str(uuid4())}),
    (
        "POST",
        "/admin/academic-periods",
        {"code": "P", "name": "P", "starts_on": "2026-01-01", "ends_on": "2026-06-30"},
    ),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_REQUESTS)
@pytest.mark.parametrize("actor", ["coordinator", "researcher"])
def test_non_administrators_cannot_administer_identity(
    client: TestClient,
    database: Engine,
    people: dict[str, UUID],
    actor: str,
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    me = sign_in(client, actor)
    with database.connect() as connection:
        assignment = connection.execute(
            select(user_roles.c.id).where(user_roles.c.user_id == people["admin"])
        ).scalar_one()
    url = API + path.format(target=people["admin"], assignment=assignment)

    response = client.request(method, url, json=body, headers=csrf(me))

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    with database.connect() as connection:
        admin_status = connection.execute(
            select(users.c.status).where(users.c.id == people["admin"])
        ).scalar_one()
        active_admin_roles = connection.execute(
            select(user_roles.c.id).where(
                user_roles.c.user_id == people["admin"], user_roles.c.revoked_at.is_(None)
            )
        ).all()
    assert admin_status == "active"
    assert len(active_admin_roles) == 1


def test_identity_administration_changes_are_audited(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    admin_me = sign_in(client, "admin")
    headers = csrf(admin_me)

    created = client.post(
        f"{API}/admin/users",
        json={
            "email": "New.Person@ResearchMAP.test",
            "display_name": "New Person",
            "temporary_password": "temporary-password-1",
        },
        headers=headers,
    )
    assert created.status_code == 201
    user_id = str(body(created)["id"])
    assert created.json()["email"] == "new.person@researchmap.test"
    assert created.json()["password_change_required"] is True
    duplicate = client.post(
        f"{API}/admin/users",
        json={
            "email": "new.person@researchmap.test",
            "display_name": "Again",
            "temporary_password": "temporary-password-1",
        },
        headers=headers,
    )
    assert duplicate.status_code == 409

    departments = cast(list[dict[str, Any]], body(client.get(f"{API}/departments"))["items"])
    cs = next(item for item in departments if item["code"] == "CS")
    wrong_scope = client.post(
        f"{API}/admin/users/{user_id}/role-assignments",
        json={"role_code": "department_coordinator", "faculty_id": cs["faculty_id"]},
        headers=headers,
    )
    assert wrong_scope.status_code == 422
    assert wrong_scope.json()["error"]["code"] == "invalid_role_scope"
    granted = client.post(
        f"{API}/admin/users/{user_id}/role-assignments",
        json={"role_code": "department_coordinator", "department_id": cs["id"]},
        headers=headers,
    )
    assert granted.status_code == 201
    assignment = granted.json()["roles"][0]["assignment_id"]
    again = client.post(
        f"{API}/admin/users/{user_id}/role-assignments",
        json={"role_code": "department_coordinator", "department_id": cs["id"]},
        headers=headers,
    )
    assert again.status_code == 409
    assert (
        client.delete(
            f"{API}/admin/users/{user_id}/role-assignments/{assignment}", headers=headers
        ).status_code
        == 204
    )
    assert (
        client.post(
            f"{API}/admin/users/{user_id}/password",
            json={"temporary_password": "another-temporary-2"},
            headers=headers,
        ).status_code
        == 204
    )

    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(user_id))
    assert [record.action for record in trail] == [
        "identity.user_created",
        "identity.role_granted",
        "identity.role_revoked",
        "identity.password_reset",
    ]
    assert {record.actor_user_id for record in trail} == {people["admin"]}
    assert {record.actor_role for record in trail} == {"system_administrator"}
    assert trail[0].request_id == created.headers["x-request-id"]
    assert "temporary-password" not in str([record.details for record in trail])


def test_temporary_password_must_be_changed_before_workspace_use(
    app_factory: Any, people: dict[str, UUID]
) -> None:
    administrator, newcomer = app_factory(), app_factory()
    admin_me = sign_in(administrator, "admin")
    created = administrator.post(
        f"{API}/admin/users",
        json={
            "email": "newcomer@researchmap.test",
            "display_name": "Newcomer",
            "temporary_password": "temporary-password-1",
        },
        headers=csrf(admin_me),
    ).json()

    me = sign_in(newcomer, "newcomer", "temporary-password-1")
    assert me["password_change_required"] is True
    blocked = newcomer.get(f"{API}/users/{created['id']}")
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "password_change_required"

    wrong = newcomer.post(
        f"{API}/auth/password",
        json={"current_password": "not-the-password", "new_password": "a-brand-new-password"},
        headers=csrf(me),
    )
    weak = newcomer.post(
        f"{API}/auth/password",
        json={"current_password": "temporary-password-1", "new_password": "short"},
        headers=csrf(me),
    )
    assert wrong.status_code == 403
    assert weak.status_code == 422

    changed = newcomer.post(
        f"{API}/auth/password",
        json={"current_password": "temporary-password-1", "new_password": "a-brand-new-password"},
        headers=csrf(me),
    )
    assert changed.status_code == 204
    assert newcomer.get(f"{API}/users/{created['id']}").status_code == 200


def test_the_last_administrator_cannot_be_removed(
    client: TestClient, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "admin")
    own_assignment = role_assignment(me, "system_administrator")

    revoke = client.delete(
        f"{API}/admin/users/{people['admin']}/role-assignments/{own_assignment}",
        headers=csrf(me),
    )
    deactivate = client.patch(
        f"{API}/admin/users/{people['admin']}", json={"status": "inactive"}, headers=csrf(me)
    )

    assert revoke.status_code == 409
    assert revoke.json()["error"]["code"] == "last_administrator"
    assert deactivate.status_code == 409
    assert deactivate.json()["error"]["code"] == "cannot_deactivate_self"


def test_organization_units_are_readable_and_administered_with_audit(
    client: TestClient, database: Engine, people: dict[str, UUID]
) -> None:
    me = sign_in(client, "admin")

    created = client.post(
        f"{API}/admin/faculties", json={"code": "ENG", "name": "Engineering"}, headers=csrf(me)
    )
    duplicate = client.post(
        f"{API}/admin/faculties", json={"code": "ENG", "name": "Again"}, headers=csrf(me)
    )

    assert created.status_code == 201
    assert duplicate.status_code == 409
    assert {item["code"] for item in client.get(f"{API}/faculties").json()["items"]} == {
        "ENG",
        "SCI",
    }
    with database.connect() as connection:
        trail = audit_trail(connection, resource_id=UUID(str(body(created)["id"])))
    assert [record.action for record in trail] == ["organization.faculty_created"]


# --- Persistence guarantees ----------------------------------------------------------


def test_audit_records_are_append_only(database: Engine, people: dict[str, UUID]) -> None:
    with pytest.raises(DBAPIError, match="append-only"), database.begin() as connection:
        connection.execute(text("UPDATE audit_records SET action = 'tampered'"))
    with pytest.raises(DBAPIError, match="append-only"), database.begin() as connection:
        connection.execute(text("DELETE FROM audit_records"))


def test_role_catalogue_matches_the_authorization_policy(database: Engine) -> None:
    with database.connect() as connection:
        rows = connection.execute(select(roles.c.code, roles.c.name, roles.c.scope_level)).all()

    assert {tuple(row) for row in rows} == {
        (role.code, role.name, role.scope_level.value) for role in ROLE_DEFINITIONS.values()
    }


def test_bootstrap_administrator_runs_only_once(database: Engine) -> None:
    with database.begin() as connection:
        first = bootstrap_admin(
            connection,
            email="Root@ResearchMAP.test",
            display_name="Root",
            password=PASSWORD,
            now=utc_now(),
        )
    with pytest.raises(GuardRefused), database.begin() as connection:
        bootstrap_admin(
            connection,
            email="second@researchmap.test",
            display_name="Second",
            password=PASSWORD,
            now=utc_now(),
        )
    with database.connect() as connection:
        actions = [record.action for record in audit_trail(connection, resource_id=first)]
    assert "identity.administrator_bootstrapped" in actions
