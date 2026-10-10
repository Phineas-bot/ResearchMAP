"""Self-service password reset from an emailed link (RM-104).

Owner decisions, 2026-10-08 and 2026-10-10 (issue #121):

- A "Forgot password?" request always gets the same answer, so it reveals nothing about
  accounts. An active password account is emailed a reset link; an account that signs in
  with a university email code is told so instead; anything else gets nothing.
- The link carries a 256-bit random token in its fragment, so the token never reaches a
  server log or a Referer header. Only its SHA-256 hash is stored: a token is too random
  to guess, so a slow password hash adds nothing. It works once and expires after
  ``TOKEN_LIFETIME``; asking again cancels any earlier unused link.
- Each account is emailed at most once per ``RESEND_INTERVAL`` and ``HOURLY_LIMIT`` times
  an hour, whatever the answer says.
- A reset sets the new password, unlocks the account and ends every session and agent
  connection, since the old password may be known to someone else. It doesn't sign in.
- The feature is on only when ``PUBLIC_BASE_URL`` says where the link should point.
"""

import hashlib
import logging
import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import Connection, func, select, update

from app.governance_audit.public import record_audit
from app.identity.agents import revoke_user_agent_connections
from app.identity.passwords import hash_password, password_problems
from app.identity.service import normalize_email, revoke_user_sessions
from app.identity.tables import password_reset_tokens, users
from app.integrations.public import MailMessage, MailSender
from app.system.settings import ConfigurationError

LOGGER = logging.getLogger(__name__)
TOKEN_LIFETIME = timedelta(minutes=30)
RESEND_INTERVAL = timedelta(minutes=2)
HOURLY_LIMIT = 5
TOKEN_BYTES = 32
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1"})
_URL = re.compile(r"https?://[^\s?#/]+(?::\d+)?/?")


class PasswordResetError(Exception):
    """A reset was refused. The message is safe to show: it reveals nothing."""

    def __init__(self, code: str, message: str, problems: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.problems = problems


INVALID_LINK = PasswordResetError(
    "reset_link_invalid", "This link is invalid or has expired. Ask for a new one."
)


@dataclass(frozen=True, slots=True)
class PasswordResetSettings:
    # Where reset links point, such as "https://researchmap.example.edu"; None turns it off.
    base_url: str | None = None

    @property
    def enabled(self) -> bool:
        return self.base_url is not None

    def requiring_mail(self, mail_configured: bool) -> "PasswordResetSettings":
        """Off without a mail server, rather than stopping startup.

        PUBLIC_BASE_URL is also set for agent access, which needs no mail. Without reset,
        the sign-in page keeps telling people to ask an administrator.
        """
        if mail_configured or not self.enabled:
            return self
        LOGGER.warning("password reset is off: it needs SMTP_HOST and MAIL_FROM")
        return PasswordResetSettings()

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "PasswordResetSettings":
        values = os.environ if environ is None else environ
        url = values.get("PUBLIC_BASE_URL", "").strip() or None
        if url is not None and not _URL.fullmatch(url):
            raise ConfigurationError(
                "Invalid password reset configuration:\n- PUBLIC_BASE_URL must be an http or "
                "https origin, such as https://researchmap.example.edu"
            )
        if url is not None and not _secure_origin(url):
            # Over plain http, anyone on the network could replace the reset page and read
            # the token and the new password. Off, like without mail: never a cleartext link.
            LOGGER.warning(
                "password reset is off: PUBLIC_BASE_URL must use https outside localhost"
            )
            return cls()
        return cls(None if url is None else url.rstrip("/"))

    def link(self, token: str) -> str:
        assert self.base_url is not None
        return f"{self.base_url}/reset-password#token={token}"


def _secure_origin(url: str) -> bool:
    """https anywhere; plain http only on this computer, for development."""
    parts = urlsplit(url)
    return parts.scheme == "https" or parts.hostname in _LOOPBACK


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _reset_message(email: str, link: str) -> MailMessage:
    minutes = int(TOKEN_LIFETIME.total_seconds() // 60)
    return MailMessage(
        to=email,
        subject="Reset your ResearchMAP password",
        body=(
            "Hello,\n\n"
            "Someone asked to reset the password of the ResearchMAP account for this "
            "address. To choose a new password, open this link:\n\n"
            f"    {link}\n\n"
            f"It works once, for the next {minutes} minutes. Resetting your password signs "
            "you out everywhere and disconnects any AI agents you connected.\n\n"
            "If you didn't ask, you can ignore this email: your password stays the same.\n\n"
            "ResearchMAP\n"
        ),
    )


def _email_code_message(email: str, settings: PasswordResetSettings) -> MailMessage:
    return MailMessage(
        to=email,
        subject="Signing in to ResearchMAP",
        body=(
            "Hello,\n\n"
            "Someone asked to reset the password of the ResearchMAP account for this "
            "address. This account has no password: it signs in with a personal code sent "
            f'to your university email. Choose "University email" at {settings.base_url}/'
            "sign-in to get one.\n\n"
            "If you didn't ask, you can ignore this email.\n\n"
            "ResearchMAP\n"
        ),
    )


def request_reset(
    connection: Connection,
    sender: MailSender,
    settings: PasswordResetSettings,
    *,
    email: str,
    now: datetime,
) -> None:
    """Email a reset link, or an explanation, or nothing. The caller answers the same.

    The email is sent last, inside the caller's transaction: if it can't be sent, the
    MailDeliveryError rolls the new link back, so no link exists that nobody received.
    """
    assert settings.enabled, "callers check the feature is on first"
    user = (
        connection.execute(
            select(users).where(users.c.email == normalize_email(email)).with_for_update()
        )
        .mappings()
        .first()
    )
    if user is None or user["status"] != "active":
        return
    recent = connection.execute(
        select(func.count(), func.max(password_reset_tokens.c.created_at)).where(
            password_reset_tokens.c.user_id == user["id"],
            password_reset_tokens.c.created_at > now - timedelta(hours=1),
        )
    ).one()
    if recent[0] >= HOURLY_LIMIT or (recent[1] is not None and recent[1] > now - RESEND_INTERVAL):
        return
    password_account = user["password_hash"] is not None
    # Every answer is recorded, so the limits hold for email-code accounts too.
    token = secrets.token_urlsafe(TOKEN_BYTES)
    connection.execute(
        update(password_reset_tokens)
        .where(
            password_reset_tokens.c.user_id == user["id"],
            password_reset_tokens.c.used_at.is_(None),
            password_reset_tokens.c.cancelled_at.is_(None),
        )
        .values(cancelled_at=now)
    )
    connection.execute(
        password_reset_tokens.insert().values(
            id=uuid4(),
            user_id=user["id"],
            # An email-code account gets no usable link: its token is never sent.
            token_hash=token_hash(token if password_account else secrets.token_urlsafe(32)),
            created_at=now,
            expires_at=now + TOKEN_LIFETIME,
            cancelled_at=None if password_account else now,
        )
    )
    record_audit(
        connection,
        action="identity.password_reset_requested",
        resource_type="user",
        resource_id=user["id"],
        actor_user_id=None,
        actor_role=None,
        occurred_at=now,
        details={"outcome": "link_sent" if password_account else "email_code_account"},
    )
    if password_account:
        sender.send(_reset_message(user["email"], settings.link(token)))
    else:
        sender.send(_email_code_message(user["email"], settings))


def complete_reset(connection: Connection, *, token: str, new_password: str, now: datetime) -> None:
    """Set the new password from a valid link, then end every session and agent connection."""
    problems = tuple(password_problems(new_password))
    if problems:
        raise PasswordResetError(
            "validation_failed", "The new password does not meet the password policy.", problems
        )
    row = (
        connection.execute(
            select(password_reset_tokens)
            .where(password_reset_tokens.c.token_hash == token_hash(token))
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if (
        row is None
        or row["used_at"] is not None
        or row["cancelled_at"] is not None
        or row["expires_at"] <= now
    ):
        raise INVALID_LINK
    user = (
        connection.execute(select(users).where(users.c.id == row["user_id"]).with_for_update())
        .mappings()
        .one()
    )
    if user["status"] != "active" or user["password_hash"] is None:
        raise INVALID_LINK
    connection.execute(
        update(password_reset_tokens)
        .where(password_reset_tokens.c.id == row["id"])
        .values(used_at=now)
    )
    connection.execute(
        update(users)
        .where(users.c.id == user["id"])
        .values(
            password_hash=hash_password(new_password),
            password_change_required=False,
            failed_sign_in_count=0,
            locked_until=None,
            updated_at=now,
        )
    )
    revoke_user_sessions(connection, user["id"], now=now)
    revoke_user_agent_connections(
        connection, user["id"], reason="password_reset", actor=None, now=now
    )
    record_audit(
        connection,
        action="identity.password_reset_completed",
        resource_type="user",
        resource_id=user["id"],
        actor_user_id=user["id"],
        actor_role=None,
        occurred_at=now,
        details={"token_id": str(row["id"])},
    )
