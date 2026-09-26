"""Shared helpers for API tests that sign in as seeded demo users."""

from typing import Any, cast

from fastapi.testclient import TestClient

from app.identity.public import CSRF_HEADER

PASSWORD = "correct-horse-battery"
API = "/api/v1"


def sign_in(client: TestClient, name: str, password: str = PASSWORD) -> dict[str, Any]:
    response = client.post(
        f"{API}/auth/sign-in",
        json={"email": f"{name}@researchmap.test", "password": password},
    )
    assert response.status_code == 200, response.text
    return cast(dict[str, Any], response.json())


def body(response: Any) -> dict[str, Any]:
    return cast(dict[str, Any], response.json())


def csrf(me: dict[str, Any]) -> dict[str, str]:
    return {CSRF_HEADER: me["csrf_token"]}


def error_without_request_id(response: Any) -> dict[str, Any]:
    error = cast(dict[str, Any], response.json()["error"])
    error.pop("request_id")
    return error


def role_assignment(me: dict[str, Any], role_code: str) -> str:
    return next(role["assignment_id"] for role in me["roles"] if role["role_code"] == role_code)
