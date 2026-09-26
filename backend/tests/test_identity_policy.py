from uuid import uuid4

import pytest

from app.identity.passwords import hash_password, password_problems, verify_password
from app.identity.policy import (
    ROLE_DEFINITIONS,
    Capability,
    ScopeGrant,
    ScopeLevel,
    scope_matches_role,
)


def test_passwords_are_hashed_and_verified_without_storing_plaintext() -> None:
    hashed = hash_password("correct-horse-battery")

    assert "correct-horse-battery" not in hashed
    assert hashed.startswith("$argon2id$")
    assert verify_password(hashed, "correct-horse-battery")
    assert not verify_password(hashed, "correct-horse-batterY")
    assert not verify_password(None, "correct-horse-battery")


def test_overlong_input_never_matches_a_truncated_password() -> None:
    password = "a" * 256
    hashed = hash_password(password)

    assert not verify_password(hashed, password + "extra")


@pytest.mark.parametrize(
    ("password", "problem"),
    [
        ("short", "at least 12 characters"),
        (" leading-space-pw", "whitespace"),
        ("x" * 257, "at most 256 bytes"),
    ],
)
def test_password_policy_rejects_weak_or_unsafe_passwords(password: str, problem: str) -> None:
    assert any(problem in message for message in password_problems(password))


def test_department_scope_reaches_only_its_department() -> None:
    faculty, department, other = uuid4(), uuid4(), uuid4()
    grant = ScopeGrant(ScopeLevel.DEPARTMENT, department_id=department)

    assert grant.covers(faculty_id=faculty, department_id=department)
    assert not grant.covers(faculty_id=faculty, department_id=other)
    assert not grant.covers(faculty_id=faculty, department_id=None)


def test_faculty_scope_reaches_its_departments_only() -> None:
    faculty = uuid4()
    grant = ScopeGrant(ScopeLevel.FACULTY, faculty_id=faculty)

    assert grant.covers(faculty_id=faculty, department_id=uuid4())
    assert not grant.covers(faculty_id=uuid4(), department_id=uuid4())


def test_role_scope_levels_are_enforced_when_granting() -> None:
    coordinator = ROLE_DEFINITIONS["department_coordinator"]
    dean = ROLE_DEFINITIONS["faculty_administrator"]
    admin = ROLE_DEFINITIONS["system_administrator"]

    assert scope_matches_role(coordinator, faculty_id=None, department_id=uuid4())
    assert not scope_matches_role(coordinator, faculty_id=uuid4(), department_id=None)
    assert scope_matches_role(dean, faculty_id=uuid4(), department_id=None)
    assert not scope_matches_role(admin, faculty_id=None, department_id=uuid4())


def test_technical_administration_grants_no_academic_workspace() -> None:
    admin = ROLE_DEFINITIONS["system_administrator"].capabilities

    assert Capability.IDENTITY_ADMINISTRATION in admin
    assert not any(capability.value.startswith("workspace.") for capability in admin)
