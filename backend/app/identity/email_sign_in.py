"""University-email sign-in with an emailed personal code (RM-094, ADR-015).

Owner decisions of 2026-10-05, recorded on issue #94:

- Only addresses whose domain is exactly one of ``EMAIL_SIGN_IN_DOMAINS`` may use it.
- The first request emails a personal code. The same code signs the person in every
  time; asking again (at most every ``RESEND_INTERVAL``) replaces it.
- The first sign-in with a correct code asks for a department and researcher type, then
  creates a researcher account there. No one approves it.
- An account signs in one way: accounts created here have no password, and password
  accounts keep their password (asking them for a code sends an explanation instead).

Requests always get the same answer, so the page reveals nothing about accounts. Only a
correct code, which proves the person reads that mailbox, shows whether one exists.
"""

import os
import re
import secrets
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Connection, select, update
from sqlalchemy.exc import IntegrityError

from app.governance_audit.public import record_audit
from app.identity.passwords import hash_password, verify_password
from app.identity.service import (
    LOCKOUT_DURATION,
    MAX_FAILED_SIGN_INS,
    IssuedSession,
    normalize_email,
    start_session,
)
from app.identity.tables import email_sign_in_codes, researcher_profiles, roles, user_roles, users
from app.integrations.public import MailMessage, MailSender
from app.organization.public import get_department, get_faculty, list_departments
from app.system.settings import ConfigurationError

# 32 symbols without 0/O or 1/I, so a code read aloud or copied by hand survives.
CODE_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"
CODE_LENGTH = 12
RESEND_INTERVAL = timedelta(minutes=10)
RESEARCHER_ROLE = "researcher"
RESEARCHER_TYPES = frozenset({"bsc_student", "masters_student", "faculty_researcher"})
_DOMAIN = re.compile(r"^(?=.{4,253}$)([a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_SEPARATORS = re.compile(r"[\s-]+")
_NAME_PARTS = re.compile(r"[._+\-]+")


@dataclass(frozen=True, slots=True)
class EmailSignInSettings:
    domains: frozenset[str] = frozenset()
    sign_in_url: str | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.domains)

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "EmailSignInSettings":
        values = os.environ if environ is None else environ
        errors: list[str] = []
        domains = frozenset(
            item.strip().lower()
            for item in values.get("EMAIL_SIGN_IN_DOMAINS", "").split(",")
            if item.strip()
        )
        for domain in sorted(domains):
            if not _DOMAIN.fullmatch(domain):
                errors.append(f"EMAIL_SIGN_IN_DOMAINS contains an invalid domain: {domain}")
        url = values.get("PUBLIC_BASE_URL", "").strip() or None
        if url is not None and not re.fullmatch(r"https?://[^\s?#]+", url):
            errors.append("PUBLIC_BASE_URL must be an http or https address")
        if errors:
            raise ConfigurationError(
                "Invalid email sign-in configuration:\n" + "\n".join(f"- {e}" for e in errors)
            )
        return cls(domains, None if url is None else url.rstrip("/") + "/sign-in")


def allowed_address(settings: EmailSignInSettings, email: str) -> bool:
    """Exact domain match: never a suffix, so look-alikes and subdomains are refused."""
    local, at, domain = normalize_email(email).rpartition("@")
    return bool(at) and bool(local) and "@" not in local and domain in settings.domains


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def format_code(code: str) -> str:
    return "-".join(code[index : index + 4] for index in range(0, len(code), 4))


def normalize_code(text: str) -> str | None:
    code = _SEPARATORS.sub("", text).upper()
    if len(code) != CODE_LENGTH or any(char not in CODE_ALPHABET for char in code):
        return None
    return code


def display_name_from_email(email: str) -> str:
    local = normalize_email(email).rpartition("@")[0]
    parts = [part for part in _NAME_PARTS.split(local) if part]
    name = " ".join(part[:1].upper() + part[1:] for part in parts) or local
    return name[:200]


@dataclass(frozen=True, slots=True)
class DepartmentChoice:
    id: UUID
    name: str
    faculty_name: str


@dataclass(frozen=True, slots=True)
class EnrollmentRequired:
    """A correct code for an address with no account yet: ask where they belong."""

    departments: tuple[DepartmentChoice, ...]


def active_department_choices(connection: Connection) -> tuple[DepartmentChoice, ...]:
    departments, _ = list_departments(connection, faculty_id=None, offset=0, limit=500)
    choices: list[DepartmentChoice] = []
    for department in departments:
        if department.status != "active":
            continue
        faculty = get_faculty(connection, department.faculty_id)
        if faculty is None or faculty.status != "active":
            continue
        choices.append(DepartmentChoice(department.id, department.name, faculty.name))
    return tuple(sorted(choices, key=lambda item: (item.faculty_name, item.name)))


def _code_message(email: str, code: str, settings: EmailSignInSettings) -> MailMessage:
    where = f" at {settings.sign_in_url}" if settings.sign_in_url else ""
    return MailMessage(
        to=email,
        subject="Your ResearchMAP sign-in code",
        body=(
            "Hello,\n\n"
            "Your personal ResearchMAP sign-in code is:\n\n"
            f"    {format_code(code)}\n\n"
            f"Use it with this email address every time you sign in{where}. Keep this "
            "email: the code stays the same unless you ask for a new one, which replaces "
            "it.\n\n"
            "If you didn't ask for this code, you can ignore this email. Nobody can sign "
            "in without it.\n\n"
            "ResearchMAP\n"
        ),
    )


def _password_account_message(email: str, settings: EmailSignInSettings) -> MailMessage:
    where = f" at {settings.sign_in_url}" if settings.sign_in_url else ""
    return MailMessage(
        to=email,
        subject="Signing in to ResearchMAP",
        body=(
            "Hello,\n\n"
            "Someone asked for a ResearchMAP sign-in code for this address. Your account "
            f'signs in with a password instead: choose "Password" on the sign-in page{where}. '
            'If you have forgotten it, choose "Forgot password?" there, or ask your '
            "ResearchMAP administrator to reset it.\n\n"
            "If you didn't ask, you can ignore this email.\n\n"
            "ResearchMAP\n"
        ),
    )


def _audit(
    connection: Connection,
    *,
    action: str,
    user_id: UUID | None,
    actor_role: str | None,
    now: datetime,
    details: dict[str, Any],
) -> None:
    record_audit(
        connection,
        action=action,
        resource_type="user",
        resource_id=user_id,
        actor_user_id=user_id,
        actor_role=actor_role,
        occurred_at=now,
        details=details,
    )


def request_code(
    connection: Connection,
    sender: MailSender,
    settings: EmailSignInSettings,
    *,
    email: str,
    now: datetime,
) -> None:
    """Email a personal code, or nothing. The caller answers the same either way.

    The email is sent last, inside the caller's transaction: if it cannot be sent, the
    MailDeliveryError rolls everything back, so no code exists that nobody received.
    """
    address = normalize_email(email)
    assert allowed_address(settings, address), "callers check the domain first"
    user = (
        connection.execute(select(users).where(users.c.email == address).with_for_update())
        .mappings()
        .first()
    )
    if user is not None and user["status"] != "active":
        return
    row = (
        connection.execute(
            select(email_sign_in_codes)
            .where(email_sign_in_codes.c.email == address)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if row is not None and row["last_sent_at"] > now - RESEND_INTERVAL:
        return

    password_account = user is not None and user["password_hash"] is not None
    code = None if password_account else new_code()
    values = {
        "user_id": None if user is None else user["id"],
        "code_hash": None if code is None else hash_password(code),
        "issued_at": None if code is None else now,
        "last_sent_at": now,
        "updated_at": now,
    }
    if row is None:
        try:
            with connection.begin_nested():
                connection.execute(
                    email_sign_in_codes.insert().values(
                        email=address, failed_attempts=0, created_at=now, **values
                    )
                )
        except IntegrityError:
            # A concurrent request for the same address won: it is sending a code now.
            return
    else:
        if password_account:
            # Keep any earlier code: this request only explains how to sign in.
            values = {"last_sent_at": now, "updated_at": now}
        connection.execute(
            update(email_sign_in_codes)
            .where(email_sign_in_codes.c.email == address)
            .values(**values)
        )
    _audit(
        connection,
        action="identity.email_code_requested",
        user_id=None if user is None else user["id"],
        actor_role=None,
        now=now,
        details={
            "email": address,
            "outcome": "password_account" if password_account else "code_sent",
            "first_code": row is None or row["code_hash"] is None,
        },
    )
    if code is None:
        sender.send(_password_account_message(address, settings))
    else:
        sender.send(_code_message(address, code, settings))


def _record_failure(connection: Connection, row: Any, *, now: datetime) -> None:
    failures = row["failed_attempts"] + 1
    locked = failures >= MAX_FAILED_SIGN_INS
    connection.execute(
        update(email_sign_in_codes)
        .where(email_sign_in_codes.c.email == row["email"])
        .values(
            failed_attempts=0 if locked else failures,
            locked_until=now + LOCKOUT_DURATION if locked else row["locked_until"],
            updated_at=now,
        )
    )
    if locked:
        _audit(
            connection,
            action="identity.email_code_locked",
            user_id=row["user_id"],
            actor_role=None,
            now=now,
            details={
                "email": row["email"],
                "lockout_minutes": int(LOCKOUT_DURATION.total_seconds() // 60),
            },
        )


def _enroll(
    connection: Connection,
    address: str,
    *,
    department_id: UUID,
    researcher_type: str,
    now: datetime,
) -> UUID | None:
    """Create the researcher account; None when the department cannot take one."""
    department = get_department(connection, department_id)
    if department is None or department.status != "active":
        return None
    faculty = get_faculty(connection, department.faculty_id)
    if faculty is None or faculty.status != "active":
        return None
    user_id = uuid4()
    connection.execute(
        users.insert().values(
            id=user_id,
            email=address,
            display_name=display_name_from_email(address),
            status="active",
            password_hash=None,
            password_change_required=False,
            failed_sign_in_count=0,
            created_at=now,
            updated_at=now,
        )
    )
    role_id = connection.execute(
        select(roles.c.id).where(roles.c.code == RESEARCHER_ROLE)
    ).scalar_one()
    assignment_id = uuid4()
    connection.execute(
        user_roles.insert().values(
            id=assignment_id,
            user_id=user_id,
            role_id=role_id,
            faculty_id=None,
            department_id=department_id,
            starts_at=now,
            ends_at=None,
            granted_by=None,
            created_at=now,
        )
    )
    connection.execute(
        researcher_profiles.insert().values(
            user_id=user_id,
            institutional_identifier=None,
            department_id=department_id,
            researcher_type=researcher_type,
            orcid=None,
            profile_visibility="internal",
            created_at=now,
            updated_at=now,
        )
    )
    _audit(
        connection,
        action="identity.user_enrolled_by_email",
        user_id=user_id,
        actor_role=None,
        now=now,
        details={
            "email": address,
            "department_id": str(department_id),
            "researcher_type": researcher_type,
            "assignment_id": str(assignment_id),
            "role_code": RESEARCHER_ROLE,
        },
    )
    return user_id


def sign_in_with_code(
    connection: Connection,
    settings: EmailSignInSettings,
    *,
    email: str,
    code: str,
    department_id: UUID | None,
    researcher_type: str | None,
    now: datetime,
) -> IssuedSession | EnrollmentRequired | None:
    """A session, a request to choose a department, or None for any failure."""
    address = normalize_email(email)
    normalized = normalize_code(code)
    row = (
        connection.execute(
            select(email_sign_in_codes)
            .where(email_sign_in_codes.c.email == address)
            .with_for_update()
        )
        .mappings()
        .first()
    )
    if (
        not allowed_address(settings, address)
        or row is None
        or row["code_hash"] is None
        or normalized is None
        or (row["locked_until"] is not None and row["locked_until"] > now)
    ):
        verify_password(None, normalized or "x")
        return None
    if not verify_password(row["code_hash"], normalized):
        _record_failure(connection, row, now=now)
        return None

    connection.execute(
        update(email_sign_in_codes)
        .where(email_sign_in_codes.c.email == address)
        .values(failed_attempts=0, locked_until=None, updated_at=now)
    )
    user = (
        connection.execute(select(users).where(users.c.email == address).with_for_update())
        .mappings()
        .first()
    )
    if user is None:
        if department_id is None or researcher_type not in RESEARCHER_TYPES:
            return EnrollmentRequired(active_department_choices(connection))
        user_id = _enroll(
            connection,
            address,
            department_id=department_id,
            researcher_type=researcher_type,
            now=now,
        )
        if user_id is None:
            return EnrollmentRequired(active_department_choices(connection))
        connection.execute(
            update(email_sign_in_codes)
            .where(email_sign_in_codes.c.email == address)
            .values(user_id=user_id)
        )
    else:
        if user["status"] != "active" or user["password_hash"] is not None:
            return None
        user_id = user["id"]
    connection.execute(
        update(users)
        .where(users.c.id == user_id)
        .values(failed_sign_in_count=0, locked_until=None, last_sign_in_at=now)
    )
    return start_session(connection, user_id, now=now, method="email_code")


__all__ = [
    "CODE_ALPHABET",
    "CODE_LENGTH",
    "RESEND_INTERVAL",
    "DepartmentChoice",
    "EmailSignInSettings",
    "EnrollmentRequired",
    "allowed_address",
    "display_name_from_email",
    "format_code",
    "normalize_code",
    "request_code",
    "sign_in_with_code",
]
