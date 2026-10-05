"""Outgoing email (RM-094): one plain-text message at a time, through SMTP.

The only V1 caller is university-email sign-in. Settings come from the environment;
credentials stay here and never reach logs, audit records or responses. A failed send
raises ``MailDeliveryError`` without the server's reply, so the caller can roll back.
"""

import logging
import os
import re
import smtplib
import ssl
from collections.abc import Mapping
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Literal, Protocol

from app.system.settings import ConfigurationError

LOGGER = logging.getLogger("researchmap.integrations.mail")
Security = Literal["starttls", "tls", "none"]
_ADDRESS = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


class MailDeliveryError(Exception):
    """The message could not be handed to the mail server."""


@dataclass(frozen=True, slots=True)
class MailMessage:
    to: str
    subject: str
    body: str


class MailSender(Protocol):
    def send(self, message: MailMessage) -> None: ...


@dataclass(frozen=True, slots=True)
class MailSettings:
    host: str | None = None
    port: int = 587
    security: Security = "starttls"
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    sender: str | None = None
    sender_name: str = "ResearchMAP"
    timeout_seconds: float = 10.0

    @property
    def configured(self) -> bool:
        return self.host is not None and self.sender is not None

    @classmethod
    def from_environment(
        cls, environ: Mapping[str, str] | None = None, *, environment: str = "development"
    ) -> "MailSettings":
        values = os.environ if environ is None else environ
        errors: list[str] = []

        def text(name: str) -> str | None:
            return values.get(name, "").strip() or None

        host = text("SMTP_HOST")
        sender = text("MAIL_FROM")
        security = (text("SMTP_SECURITY") or "starttls").lower()
        port_raw = text("SMTP_PORT") or "587"
        timeout_raw = text("SMTP_TIMEOUT_SECONDS") or "10"
        username = text("SMTP_USERNAME")
        password = values.get("SMTP_PASSWORD") or None

        port = 587
        try:
            port = int(port_raw)
            if not 1 <= port <= 65_535:
                raise ValueError
        except ValueError:
            errors.append("SMTP_PORT must be a port number")
        timeout = 10.0
        try:
            timeout = float(timeout_raw)
            if not 1 <= timeout <= 120:
                raise ValueError
        except ValueError:
            errors.append("SMTP_TIMEOUT_SECONDS must be between 1 and 120")
        if security not in {"starttls", "tls", "none"}:
            errors.append("SMTP_SECURITY must be starttls, tls or none")
        elif security == "none" and environment == "production":
            errors.append("SMTP_SECURITY none is not allowed in production")
        if sender is not None and not _ADDRESS.fullmatch(sender):
            errors.append("MAIL_FROM must be an email address")
        if (username is None) != (password is None):
            errors.append("SMTP_USERNAME and SMTP_PASSWORD must be set together")
        if (host is None) != (sender is None):
            errors.append("SMTP_HOST and MAIL_FROM must be set together")
        if errors:
            raise ConfigurationError(
                "Invalid mail configuration:\n" + "\n".join(f"- {error}" for error in errors)
            )
        return cls(
            host=host,
            port=port,
            security=security,  # type: ignore[arg-type]
            username=username,
            password=password,
            sender=sender,
            sender_name=text("MAIL_FROM_NAME") or "ResearchMAP",
            timeout_seconds=timeout,
        )


class SmtpMailSender:
    """Sends through the configured SMTP server; any failure becomes MailDeliveryError."""

    def __init__(self, settings: MailSettings) -> None:
        if not settings.configured:
            raise ConfigurationError("SMTP_HOST and MAIL_FROM are required to send email")
        self._settings = settings

    def send(self, message: MailMessage) -> None:
        settings = self._settings
        assert settings.host is not None and settings.sender is not None
        email = EmailMessage()
        email["From"] = formataddr((settings.sender_name, settings.sender))
        email["To"] = message.to
        email["Subject"] = message.subject
        email["Message-ID"] = make_msgid(domain=settings.sender.rsplit("@", 1)[1])
        email.set_content(message.body)
        try:
            if settings.security == "tls":
                client: smtplib.SMTP = smtplib.SMTP_SSL(
                    settings.host,
                    settings.port,
                    timeout=settings.timeout_seconds,
                    context=ssl.create_default_context(),
                )
            else:
                client = smtplib.SMTP(
                    settings.host, settings.port, timeout=settings.timeout_seconds
                )
            with client:
                if settings.security == "starttls":
                    client.starttls(context=ssl.create_default_context())
                if settings.username is not None and settings.password is not None:
                    client.login(settings.username, settings.password)
                client.send_message(email)
        except (OSError, smtplib.SMTPException) as error:
            # The server's reply can echo the address or credentials: keep only its type.
            LOGGER.warning("email delivery failed", extra={"failure": type(error).__name__})
            raise MailDeliveryError("The email could not be sent.") from None


class UnconfiguredMailSender:
    """Used when no SMTP server is configured: every send fails safely."""

    def send(self, message: MailMessage) -> None:
        raise MailDeliveryError("No mail server is configured.")


def build_mail_sender(settings: MailSettings) -> MailSender:
    return SmtpMailSender(settings) if settings.configured else UnconfiguredMailSender()


__all__ = [
    "MailDeliveryError",
    "MailMessage",
    "MailSender",
    "MailSettings",
    "SmtpMailSender",
    "UnconfiguredMailSender",
    "build_mail_sender",
]
