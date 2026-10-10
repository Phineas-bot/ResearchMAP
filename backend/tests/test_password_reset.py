"""Self-service password reset from an emailed link (RM-104)."""

import re
from datetime import timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, PASSWORD, body, sign_in
from conftest import AppFactory
from fastapi.testclient import TestClient
from sqlalchemy import Engine, func, select, text, update

from app.identity.password_reset import (
    HOURLY_LIMIT,
    PasswordResetSettings,
    token_hash,
)
from app.identity.public import utc_now
from app.identity.tables import password_reset_tokens, users
from app.integrations.public import MailDeliveryError, MailMessage
from app.system.settings import ConfigurationError

pytestmark = pytest.mark.postgres

SETTINGS = PasswordResetSettings("https://researchmap.example.edu")
RESEARCHER = "researcher@researchmap.test"
NEW_PASSWORD = "a much better passphrase 2026"
_LINK = re.compile(r"https://researchmap\.example\.edu/reset-password#token=([A-Za-z0-9_-]+)")


class Outbox:
    def __init__(self) -> None:
        self.messages: list[MailMessage] = []

    def send(self, message: MailMessage) -> None:
        self.messages.append(message)

    def token(self, address: str = RESEARCHER) -> str:
        message = next(item for item in reversed(self.messages) if item.to == address)
        match = _LINK.search(message.body)
        assert match is not None, message.body
        return match.group(1)


class BrokenMail:
    def send(self, message: MailMessage) -> None:
        raise MailDeliveryError("The email could not be sent.")


@pytest.fixture
def outbox() -> Outbox:
    return Outbox()


@pytest.fixture
def client(app_factory: AppFactory, outbox: Outbox) -> TestClient:
    return app_factory(password_reset=SETTINGS, mail_sender=outbox)


def ask(client: TestClient, email: str = RESEARCHER) -> Any:
    return client.post(f"{API}/auth/password-reset-requests", json={"email": email})


def reset(client: TestClient, token: str, password: str = NEW_PASSWORD) -> Any:
    return client.post(
        f"{API}/auth/password-resets", json={"token": token, "new_password": password}
    )


def tokens(database: Engine, user_id: UUID) -> list[Any]:
    with database.connect() as connection:
        return list(
            connection.execute(
                select(password_reset_tokens)
                .where(password_reset_tokens.c.user_id == user_id)
                .order_by(password_reset_tokens.c.created_at)
            ).mappings()
        )


def age_tokens(database: Engine, user_id: UUID, minutes: int) -> None:
    """Move every link of the person back in time, as if asked for earlier."""
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE password_reset_tokens SET created_at = created_at - make_interval("
                "mins => :m), expires_at = expires_at - make_interval(mins => :m) "
                "WHERE user_id = :u"
            ),
            {"m": minutes, "u": user_id},
        )


def test_a_reset_link_sets_a_new_password_once_and_ends_every_session_and_agent(
    app_factory: AppFactory,
    client: TestClient,
    outbox: Outbox,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    researcher = people["researcher"]
    signed_in = app_factory()
    sign_in(signed_in, "researcher")
    with database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO agent_clients (client_id, redirect_uris, registration, created_at)"
                " VALUES ('reset-client', CAST('[]' AS jsonb), CAST('{}' AS jsonb), now())"
            )
        )
        assignment = connection.execute(
            text("SELECT id FROM user_roles WHERE user_id = :u LIMIT 1"), {"u": researcher}
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO agent_connections (id, user_id, role_assignment_id, client_id,"
                " scopes, created_at) VALUES (:id, :u, :a, 'reset-client',"
                " CAST('[]' AS jsonb), now())"
            ),
            {"id": uuid4(), "u": researcher, "a": assignment},
        )
        connection.execute(
            update(users)
            .where(users.c.id == researcher)
            .values(failed_sign_in_count=5, locked_until=utc_now() + timedelta(minutes=15))
        )

    asked = ask(client, "  Researcher@ResearchMAP.test ")
    assert (asked.status_code, body(asked)) == (202, {"status": "accepted"})
    [message] = outbox.messages
    assert message.to == RESEARCHER
    assert message.subject == "Reset your ResearchMAP password"
    token = outbox.token()
    [stored] = tokens(database, researcher)
    # Only the hash is kept, and the link lasts 30 minutes.
    assert stored["token_hash"] == token_hash(token) != token
    assert stored["expires_at"] - stored["created_at"] == timedelta(minutes=30)

    done = reset(client, token)
    assert done.status_code == 204, done.text

    assert signed_in.get(f"{API}/me").status_code == 401
    assert sign_in(app_factory(), "researcher", NEW_PASSWORD)["user"]["email"] == RESEARCHER
    old = app_factory().post(
        f"{API}/auth/sign-in", json={"email": RESEARCHER, "password": PASSWORD}
    )
    assert old.status_code == 401
    again = reset(client, token, "yet another passphrase 2026")
    assert (again.status_code, body(again)["error"]["code"]) == (400, "reset_link_invalid")
    with database.connect() as connection:
        revoked = connection.execute(
            text("SELECT revoked_reason FROM agent_connections WHERE user_id = :u"),
            {"u": researcher},
        ).scalar_one()
        audited = connection.execute(
            text(
                "SELECT action, details::text FROM audit_records "
                "WHERE action LIKE 'identity.password_reset_%' ORDER BY occurred_at"
            )
        ).all()
    assert revoked == "password_reset"
    assert [action for action, _ in audited] == [
        "identity.password_reset_requested",
        "identity.password_reset_completed",
    ]
    for _, details in audited:
        assert token not in details and NEW_PASSWORD not in details


def test_every_address_gets_the_same_answer_and_only_password_accounts_get_a_link(
    client: TestClient, outbox: Outbox, database: Engine, people: dict[str, UUID]
) -> None:
    with database.begin() as connection:
        connection.execute(
            update(users).where(users.c.id == people["mathematician"]).values(status="inactive")
        )
        connection.execute(
            update(users).where(users.c.id == people["coordinator"]).values(password_hash=None)
        )

    answers = [
        ask(client, email)
        for email in (
            "nobody@researchmap.test",
            "mathematician@researchmap.test",
            "coordinator@researchmap.test",
        )
    ]

    assert {(item.status_code, item.text) for item in answers} == {(202, '{"status":"accepted"}')}
    # Only the email-code account hears back, and only to be told how it signs in.
    [message] = outbox.messages
    assert message.to == "coordinator@researchmap.test"
    assert "university email" in message.body and "#token=" not in message.body
    with database.connect() as connection:
        usable = connection.execute(
            select(func.count())
            .select_from(password_reset_tokens)
            .where(password_reset_tokens.c.cancelled_at.is_(None))
        ).scalar_one()
    assert usable == 0


def test_requests_are_limited_per_account_and_a_new_link_cancels_the_last(
    client: TestClient, outbox: Outbox, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = people["researcher"]
    assert ask(client).status_code == 202
    first = outbox.token()
    assert ask(client).status_code == 202
    # Within two minutes, no second email.
    assert len(outbox.messages) == 1

    age_tokens(database, researcher, 3)
    assert ask(client).status_code == 202
    second = outbox.token()
    assert second != first
    assert (reset(client, first).status_code, len(outbox.messages)) == (400, 2)

    for _ in range(HOURLY_LIMIT - 2):
        age_tokens(database, researcher, 3)
        assert ask(client).status_code == 202
    assert len(outbox.messages) == HOURLY_LIMIT
    age_tokens(database, researcher, 3)
    assert ask(client).status_code == 202
    assert len(outbox.messages) == HOURLY_LIMIT  # The hourly limit holds.


def test_an_expired_link_or_a_weak_password_changes_nothing(
    app_factory: AppFactory,
    client: TestClient,
    outbox: Outbox,
    database: Engine,
    people: dict[str, UUID],
) -> None:
    ask(client)
    token = outbox.token()

    weak = reset(client, token, "short")
    assert weak.status_code == 422
    assert body(weak)["error"]["details"]["field_errors"][0]["field"] == "body.new_password"
    # The link still works after a refused password.
    age_tokens(database, people["researcher"], 31)
    expired = reset(client, token)
    assert (expired.status_code, body(expired)["error"]["code"]) == (400, "reset_link_invalid")
    assert sign_in(app_factory(), "researcher")["user"]["email"] == RESEARCHER
    unknown = reset(client, "x" * 43)
    assert body(unknown)["error"] == body(expired)["error"] | {
        "request_id": body(unknown)["error"]["request_id"]
    }


def test_a_failed_email_leaves_no_link(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    broken = app_factory(password_reset=SETTINGS, mail_sender=BrokenMail())

    response = ask(broken)

    # The same answer as for an unknown address: a failure would reveal the account.
    assert (response.status_code, body(response)) == (202, {"status": "accepted"})
    assert tokens(database, people["researcher"]) == []


def test_reset_is_off_without_a_public_address(
    app_factory: AppFactory, client: TestClient, people: dict[str, UUID]
) -> None:
    off = app_factory()

    assert body(off.get(f"{API}/auth/sign-in-options"))["password_reset_enabled"] is False
    assert body(client.get(f"{API}/auth/sign-in-options"))["password_reset_enabled"] is True
    for response in (ask(off), reset(off, "x" * 43)):
        assert (response.status_code, body(response)["error"]["code"]) == (
            404,
            "password_reset_unavailable",
        )


def test_settings_need_an_origin() -> None:
    assert PasswordResetSettings.from_environment({}).enabled is False
    assert (
        PasswordResetSettings.from_environment({"PUBLIC_BASE_URL": "https://r.example.edu/"}).link(
            "abc"
        )
        == "https://r.example.edu/reset-password#token=abc"
    )
    with pytest.raises(ConfigurationError, match="PUBLIC_BASE_URL"):
        PasswordResetSettings.from_environment({"PUBLIC_BASE_URL": "ftp://example.edu/path"})
    # Without a mail server it is off, so a deployment that sets PUBLIC_BASE_URL only for
    # agent access still starts.
    # Plain http only on this computer: elsewhere the reset page could be replaced.
    for origin in ("http://localhost:3000", "http://127.0.0.1:8080", "http://[::1]:3000"):
        assert PasswordResetSettings.from_environment({"PUBLIC_BASE_URL": origin}).enabled
    for origin in ("http://researchmap.example.edu", "http://10.0.0.5:3000"):
        assert not PasswordResetSettings.from_environment({"PUBLIC_BASE_URL": origin}).enabled
    configured = PasswordResetSettings("https://r.example.edu")
    assert configured.requiring_mail(True) is configured
    assert configured.requiring_mail(False).enabled is False
