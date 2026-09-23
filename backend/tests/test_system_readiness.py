from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from app.main import create_app
from app.system.readiness import DependencyCheck, DocumentStorageChecker, ReadinessService


def dependency(name: str, ready: bool, detail: str) -> DependencyCheck:
    return DependencyCheck(name=name, ready=ready, detail=detail)


@pytest.fixture
def app_factory() -> Callable[[list[DependencyCheck]], FastAPI]:
    def build(checks: list[DependencyCheck]) -> FastAPI:
        service = ReadinessService(checkers=[lambda check=check: check for check in checks])
        return create_app(readiness_service=service)

    return build


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.mark.anyio
async def test_readiness_reports_every_dependency_when_stack_is_ready(
    app_factory: Callable[[list[DependencyCheck]], FastAPI],
) -> None:
    app = app_factory(
        [
            dependency("postgres", True, "accepting connections"),
            dependency("neo4j", True, "query succeeded"),
            dependency("document_storage", True, "writable"),
        ]
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/system/readiness")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ready",
        "dependencies": [
            {"name": "postgres", "status": "ready", "detail": "accepting connections"},
            {"name": "neo4j", "status": "ready", "detail": "query succeeded"},
            {"name": "document_storage", "status": "ready", "detail": "writable"},
        ],
    }


@pytest.mark.anyio
async def test_readiness_is_truthfully_degraded_when_a_dependency_is_unavailable(
    app_factory: Callable[[list[DependencyCheck]], FastAPI],
) -> None:
    app = app_factory(
        [
            dependency("postgres", True, "accepting connections"),
            dependency("neo4j", False, "unavailable; check the Neo4j service"),
            dependency("document_storage", True, "writable"),
        ]
    )

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/system/readiness")

    assert response.status_code == 503
    assert response.json()["status"] == "degraded"
    assert response.json()["dependencies"][1] == {
        "name": "neo4j",
        "status": "unavailable",
        "detail": "unavailable; check the Neo4j service",
    }


@pytest.mark.anyio
async def test_liveness_does_not_claim_dependency_readiness(
    app_factory: Callable[[list[DependencyCheck]], FastAPI],
) -> None:
    app = app_factory([dependency("postgres", False, "unavailable")])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/system/health")

    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


def test_document_storage_probe_checks_a_real_write(tmp_path: Path) -> None:
    writable = DocumentStorageChecker(str(tmp_path / "documents"))()
    blocked_path = tmp_path / "not-a-directory"
    blocked_path.write_text("file blocks directory creation", encoding="utf-8")
    unavailable = DocumentStorageChecker(str(blocked_path))()

    assert writable == DependencyCheck("document_storage", True, "writable")
    assert unavailable == DependencyCheck(
        "document_storage",
        False,
        "not writable; check the document-storage volume",
    )


def test_unexpected_probe_failure_is_isolated_and_redacted() -> None:
    class BrokenChecker:
        name = "postgres"

        def __call__(self) -> DependencyCheck:
            raise RuntimeError("secret connection string")

    result = ReadinessService([BrokenChecker()]).check()

    assert result == (
        DependencyCheck(
            name="postgres",
            ready=False,
            detail="check failed; inspect the service logs",
        ),
    )
