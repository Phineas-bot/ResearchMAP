from uuid import UUID

import pytest
from fastapi import Query
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.system.readiness import ReadinessService


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def empty_readiness_service() -> ReadinessService:
    return ReadinessService(checkers=[])


def assert_request_id(response_body: dict[str, object], response_header: str) -> None:
    request_id = str(response_body["error"]["request_id"])  # type: ignore[index]
    assert str(UUID(request_id)) == request_id
    assert response_header == request_id


def test_openapi_documents_the_problem_response_contract() -> None:
    schema = create_app(readiness_service=empty_readiness_service()).openapi()

    not_found = schema["paths"]["/api/v1/system/health"]["get"]["responses"]["404"]
    assert not_found["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ProblemResponse"
    }
    assert schema["components"]["schemas"]["ProblemDetail"]["required"] == [
        "code",
        "message",
        "details",
        "request_id",
    ]


@pytest.mark.anyio
async def test_unknown_route_uses_the_stable_problem_contract() -> None:
    app = create_app(readiness_service=empty_readiness_service())

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/does-not-exist")

    assert response.status_code == 404
    assert response.json()["error"] | {"request_id": "ignored"} == {
        "code": "not_found",
        "message": "Resource not found.",
        "details": {},
        "request_id": "ignored",
    }
    assert_request_id(response.json(), response.headers["x-request-id"])


@pytest.mark.anyio
async def test_validation_problem_reports_fields_without_echoing_input() -> None:
    app = create_app(readiness_service=empty_readiness_service())

    @app.get("/api/v1/test-validation")
    def validation_route(limit: int = Query(ge=1, le=100)) -> dict[str, int]:
        return {"limit": limit}

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/test-validation?limit=secret-value")

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"
    assert response.json()["error"]["details"]["field_errors"] == [
        {
            "field": "query.limit",
            "message": "Input should be a valid integer, unable to parse string as an integer",
            "type": "int_parsing",
        }
    ]
    assert "secret-value" not in response.text


@pytest.mark.anyio
async def test_unexpected_failure_is_redacted() -> None:
    app = create_app(readiness_service=empty_readiness_service())

    @app.get("/api/v1/test-failure")
    def failure_route() -> None:
        raise RuntimeError("database password leaked")

    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/test-failure")

    assert response.status_code == 500
    assert response.json()["error"]["code"] == "internal_error"
    assert response.json()["error"]["message"] == "An unexpected error occurred."
    assert "database password leaked" not in response.text
