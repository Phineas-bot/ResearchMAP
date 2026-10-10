"""University-email sign-in, account administration and the remembered role (RM-094)."""

import logging
import re
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from api_support import API, PASSWORD, body, csrf, role_assignment, sign_in
from conftest import AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, update

from app.identity.email_sign_in import (
    CODE_ALPHABET,
    EmailSignInSettings,
    allowed_address,
    display_name_from_email,
    format_code,
    normalize_code,
)
from app.identity.public import utc_now
from app.identity.tables import email_sign_in_codes, researcher_profiles, user_roles, users
from app.integrations.public import MailDeliveryError, MailMessage, MailSettings
from app.system.settings import ConfigurationError

DOMAIN = "ictuniversity.edu.cm"
SETTINGS = EmailSignInSettings(frozenset({DOMAIN}), "https://researchmap.example/sign-in")
STUDENT = f"jane.doe@{DOMAIN}"
_CODE = re.compile(r"^\s+([0-9A-Z]{4}-[0-9A-Z]{4}-[0-9A-Z]{4})$", re.MULTILINE)


class Outbox:
    def __init__(self) -> None:
        self.messages: list[MailMessage] = []

    def send(self, message: MailMessage) -> None:
        self.messages.append(message)

    def code(self, address: str) -> str:
        message = next(m for m in reversed(self.messages) if m.to == address)
        match = _CODE.search(message.body)
        assert match is not None, message.body
        return match.group(1)


class BrokenMail:
    def send(self, message: MailMessage) -> None:
        raise MailDeliveryError("The email could not be sent.")


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


@pytest.fixture
def university(app_factory: AppFactory, outbox: Outbox) -> TestClient:
    return app_factory(email_sign_in=SETTINGS, mail_sender=outbox)


def department_ids(database: Engine) -> dict[str, UUID]:
    from app.organization.tables import departments

    with database.connect() as connection:
        return dict(connection.execute(select(departments.c.code, departments.c.id)).all())


def request_code(client: TestClient, email: str = STUDENT) -> Any:
    return client.post(f"{API}/auth/email-code", json={"email": email})


def code_sign_in(client: TestClient, code: str, email: str = STUDENT, **extra: Any) -> Any:
    return client.post(
        f"{API}/auth/email-code/sign-in", json={"email": email, "code": code, **extra}
    )


def enroll(client: TestClient, outbox: Outbox, database: Engine) -> dict[str, Any]:
    assert request_code(client).status_code == 202
    response = code_sign_in(
        client,
        outbox.code(STUDENT),
        department_id=str(department_ids(database)["CS"]),
        researcher_type="masters_student",
    )
    assert response.status_code == 200, response.text
    return body(response)


# --- Rules -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("address", "allowed"),
    [
        (STUDENT, True),
        ("Jane.Doe@ICTUniversity.EDU.cm ", True),
        ("student@student.ictuniversity.edu.cm", False),
        ("student@fake-ictuniversity.edu.cm", False),
        ("student@ictuniversity.edu.cm.example.com", False),
        ("student@ictuniversity.edu.com", False),
        ("a@b@ictuniversity.edu.cm", False),
        ("@ictuniversity.edu.cm", False),
        ("ictuniversity.edu.cm", False),
    ],
)
def test_only_the_exact_configured_domain_is_allowed(address: str, allowed: bool) -> None:
    assert allowed_address(SETTINGS, address) is allowed


def test_codes_are_typeable_and_normalized() -> None:
    assert len(CODE_ALPHABET) == 32 and not set("01IO") & set(CODE_ALPHABET)
    assert format_code("K7QM4XPA9TRC") == "K7QM-4XPA-9TRC"
    assert normalize_code(" k7qm-4xpa 9trc ") == "K7QM4XPA9TRC"
    assert normalize_code("K7QM-4XPA-9TR") is None
    assert normalize_code("K7QM-4XPA-9TR0") is None
    assert display_name_from_email(STUDENT) == "Jane Doe"
    assert display_name_from_email(f"o_neil-smith@{DOMAIN}") == "O Neil Smith"


def test_settings_are_validated() -> None:
    assert not EmailSignInSettings.from_environment({}).enabled
    loaded = EmailSignInSettings.from_environment(
        {
            "EMAIL_SIGN_IN_DOMAINS": " ICTUniversity.edu.cm ",
            "PUBLIC_BASE_URL": "https://rm.example/",
        }
    )
    assert loaded.domains == {DOMAIN} and loaded.sign_in_url == "https://rm.example/sign-in"
    with pytest.raises(ConfigurationError):
        EmailSignInSettings.from_environment({"EMAIL_SIGN_IN_DOMAINS": "not a domain"})

    mail = MailSettings.from_environment(
        {
            "SMTP_HOST": "smtp.example",
            "MAIL_FROM": "noreply@example.org",
            "SMTP_USERNAME": "me",
            "SMTP_PASSWORD": "app-password-secret",
        }
    )
    assert mail.configured and mail.security == "starttls" and mail.port == 587
    assert "app-password-secret" not in repr(mail)
    for invalid, environment in [
        ({"SMTP_HOST": "smtp.example"}, "development"),
        ({"SMTP_HOST": "h", "MAIL_FROM": "x@y.z", "SMTP_USERNAME": "me"}, "development"),
        ({"SMTP_HOST": "h", "MAIL_FROM": "x@y.z", "SMTP_PORT": "99999"}, "development"),
        ({"SMTP_HOST": "h", "MAIL_FROM": "x@y.z", "SMTP_SECURITY": "none"}, "production"),
    ]:
        with pytest.raises(ConfigurationError):
            MailSettings.from_environment(invalid, environment=environment)


# --- First sign-in and returning sign-in -------------------------------------------------


@pytest.mark.postgres
def test_first_sign_in_asks_for_a_department_then_creates_a_researcher(
    university: TestClient, outbox: Outbox, database: Engine, people: dict[str, UUID]
) -> None:
    options = body(university.get(f"{API}/auth/sign-in-options"))
    assert options == {
        "email_code_enabled": True,
        "email_code_domains": [DOMAIN],
        "password_reset_enabled": False,
    }

    assert request_code(university, "Jane.Doe@ICTUniversity.edu.cm").status_code == 202
    [message] = outbox.messages
    assert message.to == STUDENT and message.subject == "Your ResearchMAP sign-in code"
    assert "https://researchmap.example/sign-in" in message.body
    code = outbox.code(STUDENT)
    with database.connect() as connection:
        stored = connection.execute(select(email_sign_in_codes)).mappings().one()
        assert connection.execute(select(users).where(users.c.email == STUDENT)).first() is None
    assert stored["code_hash"].startswith("$argon2id$")
    assert code.replace("-", "") not in str(dict(stored))

    assert code_sign_in(university, "AAAA-BBBB-CCCC").status_code == 401
    needed = code_sign_in(university, code.lower())
    assert needed.status_code == 409
    problem = needed.json()["error"]
    assert problem["code"] == "enrollment_required"
    assert {item["name"] for item in problem["details"]["departments"]} == {
        "Computer Science",
        "Mathematics",
    }

    cs = department_ids(database)["CS"]
    me = body(
        code_sign_in(university, code, department_id=str(cs), researcher_type="masters_student")
    )
    assert me["user"]["email"] == STUDENT and me["user"]["display_name"] == "Jane Doe"
    assert me["active_role"]["role_code"] == "researcher"
    assert me["active_role"]["scope"]["department"]["id"] == str(cs)
    assert me["researcher_profile"]["researcher_type"] == "masters_student"
    assert me["password_change_required"] is False
    with database.connect() as connection:
        user = connection.execute(select(users).where(users.c.email == STUDENT)).mappings().one()
        assert user["password_hash"] is None
        profile = (
            connection.execute(
                select(researcher_profiles).where(researcher_profiles.c.user_id == user["id"])
            )
            .mappings()
            .one()
        )
        assert profile["department_id"] == cs
        assignments = connection.execute(
            select(user_roles.c.id).where(user_roles.c.user_id == user["id"])
        ).all()
    assert len(assignments) == 1

    # The same code works again, written any way the person types it.
    assert university.post(f"{API}/auth/sign-out", headers=csrf(me)).status_code == 204
    again = code_sign_in(university, code.replace("-", " "), email="JANE.DOE@ictuniversity.edu.cm")
    assert again.status_code == 200
    assert body(again)["user"]["id"] == me["user"]["id"]
    assert len(outbox.messages) == 1


@pytest.mark.postgres
def test_a_new_code_replaces_the_old_one_at_most_every_ten_minutes(
    university: TestClient, outbox: Outbox, database: Engine, people: dict[str, UUID]
) -> None:
    enroll(university, outbox, database)
    first = outbox.code(STUDENT)

    assert request_code(university).status_code == 202
    assert len(outbox.messages) == 1

    with database.begin() as connection:
        connection.execute(
            update(email_sign_in_codes).values(last_sent_at=utc_now() - timedelta(minutes=11))
        )
    assert request_code(university).status_code == 202
    assert len(outbox.messages) == 2
    second = outbox.code(STUDENT)
    assert second != first
    assert code_sign_in(university, first).status_code == 401
    assert code_sign_in(university, second).status_code == 200


@pytest.mark.postgres
def test_requests_reveal_nothing_about_accounts(
    app_factory: AppFactory,
    outbox: Outbox,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    client = app_factory(email_sign_in=SETTINGS, mail_sender=outbox)
    enroll(client, outbox, database)
    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    for email, status in [(f"staff@{DOMAIN}", "active"), (f"gone@{DOMAIN}", "inactive")]:
        created = admin.post(
            f"{API}/admin/users",
            json={"email": email, "display_name": "Staff", "temporary_password": PASSWORD},
            headers=csrf(admin_me),
        )
        assert created.status_code == 201, created.text
        if status == "inactive":
            admin.patch(
                f"{API}/admin/users/{created.json()['id']}",
                json={"status": "inactive"},
                headers=csrf(admin_me),
            )
    with database.begin() as connection:
        connection.execute(
            update(email_sign_in_codes).values(last_sent_at=utc_now() - timedelta(hours=1))
        )
    outbox.messages.clear()

    answers = [
        request_code(client, email).json()
        for email in (f"newcomer@{DOMAIN}", STUDENT, f"staff@{DOMAIN}", f"gone@{DOMAIN}")
    ]

    assert answers == [{"status": "accepted"}] * 4
    sent = {message.to: message for message in outbox.messages}
    assert set(sent) == {f"newcomer@{DOMAIN}", STUDENT, f"staff@{DOMAIN}"}
    assert sent[f"staff@{DOMAIN}"].subject == "Signing in to ResearchMAP"
    assert _CODE.search(sent[f"staff@{DOMAIN}"].body) is None
    # A password account never signs in with a code, and keeps its password.
    assert code_sign_in(client, "AAAA-BBBB-CCCC", email=f"staff@{DOMAIN}").status_code == 401
    password = client.post(
        f"{API}/auth/sign-in", json={"email": f"staff@{DOMAIN}", "password": PASSWORD}
    )
    assert password.status_code == 200


@pytest.mark.postgres
@pytest.mark.parametrize(
    "address", [f"jane@student.{DOMAIN}", "jane@gmail.com", f"jane@{DOMAIN}.evil.example"]
)
def test_other_domains_are_refused(
    university: TestClient, outbox: Outbox, people: dict[str, UUID], address: str
) -> None:
    refused = request_code(university, address)

    assert refused.status_code == 422
    assert refused.json()["error"]["code"] == "email_domain_not_allowed"
    assert code_sign_in(university, "AAAA-BBBB-CCCC", email=address).status_code == 401
    assert outbox.messages == []


@pytest.mark.postgres
def test_university_sign_in_is_off_without_a_configured_domain(
    client: TestClient, people: dict[str, UUID]
) -> None:
    assert body(client.get(f"{API}/auth/sign-in-options"))["email_code_enabled"] is False
    assert request_code(client).status_code == 422
    assert code_sign_in(client, "AAAA-BBBB-CCCC").status_code == 422


@pytest.mark.postgres
def test_a_failed_email_leaves_nothing_behind(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    client = app_factory(email_sign_in=SETTINGS, mail_sender=BrokenMail())

    response = request_code(client)

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "email_unavailable"
    with database.connect() as connection:
        assert connection.execute(select(email_sign_in_codes)).first() is None


@pytest.mark.postgres
def test_wrong_codes_lock_the_address_until_an_administrator_unlocks_it(
    app_factory: AppFactory, outbox: Outbox, database: Engine, people: dict[str, UUID]
) -> None:
    client = app_factory(email_sign_in=SETTINGS, mail_sender=outbox)
    me = enroll(client, outbox, database)
    client.post(f"{API}/auth/sign-out", headers=csrf(me))
    code = outbox.code(STUDENT)

    for _ in range(5):
        assert code_sign_in(client, "AAAA-BBBB-CCCC").status_code == 401
    assert code_sign_in(client, code).status_code == 401

    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    listed = body(admin.get(f"{API}/admin/users?page_size=100"))["items"]
    student = next(item for item in listed if item["email"] == STUDENT)
    assert student["sign_in_method"] == "email_code"
    assert student["locked_until"] is not None
    unlocked = admin.post(f"{API}/admin/users/{student['id']}/unlock", headers=csrf(admin_me))
    assert unlocked.status_code == 200
    assert body(unlocked)["locked_until"] is None
    assert code_sign_in(client, code).status_code == 200

    # One sign-in method per account: an email-code account gets no password.
    refused = admin.post(
        f"{API}/admin/users/{student['id']}/password",
        json={"temporary_password": PASSWORD},
        headers=csrf(admin_me),
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "email_code_account"


@pytest.mark.postgres
def test_password_lockouts_are_shown_and_unlocked(
    app_factory: AppFactory, people: dict[str, UUID]
) -> None:
    visitor = app_factory()
    for _ in range(5):
        visitor.post(
            f"{API}/auth/sign-in",
            json={"email": "researcher@researchmap.test", "password": "wrong-password-1"},
        )
    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    researcher = body(admin.get(f"{API}/admin/users?page_size=100"))["items"]
    locked = next(item for item in researcher if item["email"] == "researcher@researchmap.test")
    assert locked["sign_in_method"] == "password" and locked["locked_until"] is not None

    admin.post(f"{API}/admin/users/{people['researcher']}/unlock", headers=csrf(admin_me))

    assert sign_in(visitor, "researcher")["user"]["id"] == str(people["researcher"])


@pytest.mark.postgres
def test_codes_and_secrets_never_reach_audit_records_or_logs(
    university: TestClient,
    outbox: Outbox,
    database: Engine,
    people: dict[str, UUID],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)

    me = enroll(university, outbox, database)
    code = outbox.code(STUDENT).replace("-", "")

    from app.governance_audit.tables import audit_records

    with database.connect() as connection:
        rows = connection.execute(select(audit_records.c.action, audit_records.c.details)).all()
    actions = {row.action for row in rows}
    assert {
        "identity.email_code_requested",
        "identity.user_enrolled_by_email",
        "identity.signed_in",
    } <= actions
    signed_in = [row.details for row in rows if row.action == "identity.signed_in"]
    assert signed_in[-1]["method"] == "email_code"
    assert all(code not in str(row.details) for row in rows)
    assert code not in caplog.text and code not in str(me)


# --- Remembered role ---------------------------------------------------------------------


@pytest.mark.postgres
def test_sign_in_resumes_the_last_valid_role(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    admin = app_factory()
    admin_me = sign_in(admin, "admin")
    granted = admin.post(
        f"{API}/admin/users/{people['researcher']}/role-assignments",
        json={"role_code": "supervisor", "department_id": str(department_ids(database)["CS"])},
        headers=csrf(admin_me),
    )
    # The demo researcher may already supervise in CS; either way they hold both roles.
    assert granted.status_code in {201, 409}, granted.text

    user = app_factory()
    me = sign_in(user, "researcher")
    assert me["active_role"]["role_code"] == "researcher"
    supervisor = role_assignment(me, "supervisor")
    switched = user.put(
        f"{API}/me/active-role", json={"assignment_id": supervisor}, headers=csrf(me)
    )
    assert switched.status_code == 200

    assert sign_in(app_factory(), "researcher")["active_role"]["role_code"] == "supervisor"

    revoked = admin.delete(
        f"{API}/admin/users/{people['researcher']}/role-assignments/{supervisor}",
        headers=csrf(admin_me),
    )
    assert revoked.status_code == 204
    assert sign_in(app_factory(), "researcher")["active_role"]["role_code"] == "researcher"


def test_compose_and_env_example_forward_every_sign_in_and_mail_setting() -> None:
    """Compose passes only mapped variables into the API container (no ``env_file``)."""
    from pathlib import Path

    from app.identity import email_sign_in
    from app.integrations import mail

    repository = Path(__file__).resolve().parents[2]
    compose = repository / "compose.yaml"
    if not compose.exists():
        pytest.skip("compose.yaml is outside this checkout (backend-only image)")
    read = {
        name
        for module in (mail, email_sign_in)
        for name in re.findall(
            r'"((?:SMTP|MAIL|EMAIL_SIGN_IN|PUBLIC_BASE)_?[A-Z_]*)"',
            Path(str(module.__file__)).read_text("utf-8"),
        )
    }
    api_service = re.search(r"(?ms)^  api:\n(.*?)(?=^  \S)", compose.read_text("utf-8"))
    assert api_service is not None
    forwarded = set(re.findall(r"(?m)^\s+([A-Z_]+):", api_service.group(1)))
    documented = set(
        re.findall(r"(?m)^([A-Z_]+)=", (repository / ".env.example").read_text("utf-8"))
    )

    assert {"SMTP_HOST", "MAIL_FROM", "EMAIL_SIGN_IN_DOMAINS", "PUBLIC_BASE_URL"} <= read
    assert read - forwarded == set()
    assert read - documented == set()
