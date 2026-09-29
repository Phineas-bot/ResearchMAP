"""Resilient, owner-controlled repository links for software outputs (RM-062)."""

from datetime import UTC, datetime
from typing import Any, cast
from uuid import uuid4

import pytest
from api_support import API, body, csrf, error_without_request_id
from conftest import AppFactory
from fastapi import FastAPI
from research_support import Actor, approved_work
from sqlalchemy import Engine, text

from app.integrations.repositories import (
    RepositoryMetadata,
    RepositoryProviderError,
)

pytestmark = pytest.mark.postgres


class StubRepositoryProvider:
    provider = "github"
    adapter_version = "stub-v1"

    def __init__(self, *results: RepositoryMetadata | RepositoryProviderError) -> None:
        self.results = list(results)
        self.calls: list[tuple[str, str]] = []

    def fetch(self, owner: str, name: str) -> RepositoryMetadata:
        self.calls.append((owner, name))
        result = self.results.pop(0)
        if isinstance(result, RepositoryProviderError):
            raise result
        return result


def actor(app_factory: AppFactory, name: str, provider: StubRepositoryProvider) -> Actor:
    found = Actor(app_factory(), name)
    cast(FastAPI, found.client.app).state.repository_provider = provider
    return found


def add_output(actor: Actor, work_id: str, output_type: str = "SOFTWARE") -> dict[str, Any]:
    response = actor.client.post(
        f"{API}/research-works/{work_id}/outputs",
        json={"output_type": output_type, "title": "Occupancy sensor firmware"},
        headers=csrf(actor.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text
    return body(response)


def metadata() -> RepositoryMetadata:
    return RepositoryMetadata(
        provider_repository_id="984321",
        canonical_url="https://github.com/researchmap/sensor-firmware",
        owner="researchmap",
        name="sensor-firmware",
        description="Firmware for the campus occupancy sensor study.",
        default_branch="main",
        primary_language="Rust",
        license_spdx="MIT",
        visibility="public",
        archived=False,
        provider_updated_at=datetime(2026, 9, 28, 8, 30, tzinfo=UTC),
    )


def test_owner_syncs_allowlisted_metadata_and_outage_preserves_the_cache(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = StubRepositoryProvider(
        metadata(),
        RepositoryProviderError("unavailable", "upstream included secret ghp_do-not-leak"),
    )
    work_id = approved_work(app_factory)
    owner = actor(app_factory, "researcher", provider)
    output = add_output(owner, work_id)

    linked = owner.client.post(
        f"{API}/research-outputs/{output['id']}/repositories",
        json={"repository_url": "https://github.com/researchmap/sensor-firmware"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert linked.status_code == 201, linked.text
    link = body(linked)
    assert link["provider"] == "github"
    assert link["can_manage"] is True
    assert link["sync"]["status"] == "never_synced"

    synced = owner.client.post(f"{API}/repository-links/{link['id']}/sync", headers=csrf(owner.me))
    assert synced.status_code == 200, synced.text
    healthy = body(synced)
    assert healthy["sync"]["status"] == "healthy"
    assert healthy["sync"]["provider"] == "github"
    assert healthy["sync"]["adapter_version"] == "stub-v1"
    assert healthy["metadata"] == {
        "repository_id": "984321",
        "url": "https://github.com/researchmap/sensor-firmware",
        "owner": "researchmap",
        "name": "sensor-firmware",
        "description": "Firmware for the campus occupancy sensor study.",
        "default_branch": "main",
        "primary_language": "Rust",
        "license_spdx": "MIT",
        "visibility": "public",
        "archived": False,
        "provider_updated_at": "2026-09-28T08:30:00Z",
    }
    first_success = healthy["sync"]["last_success_at"]

    degraded = owner.client.post(
        f"{API}/repository-links/{link['id']}/sync", headers=csrf(owner.me)
    )
    assert degraded.status_code == 200, degraded.text
    stale = body(degraded)
    assert stale["sync"]["status"] == "unavailable"
    assert stale["sync"]["last_success_at"] == first_success
    assert stale["metadata"] == healthy["metadata"]
    assert "ghp_" not in degraded.text
    assert owner.client.get(f"{API}/research-outputs/{output['id']}").status_code == 200
    assert provider.calls == [
        ("researchmap", "sensor-firmware"),
        ("researchmap", "sensor-firmware"),
    ]
    with database.connect() as connection:
        row = (
            connection.execute(
                text(
                    "SELECT sync_status, last_error_code, last_success_at "
                    "FROM repository_metadata WHERE repository_link_id = :link"
                ),
                {"link": link["id"]},
            )
            .mappings()
            .one()
        )
        event = connection.execute(
            text(
                "SELECT payload FROM outbox_events "
                "WHERE event_type = 'collaboration_recognition.repository_sync_failed'"
            )
        ).scalar_one()
        audit_details = connection.execute(
            text("SELECT details FROM audit_records WHERE action = 'repository_link.sync_failed'")
        ).scalar_one()
    assert row["sync_status"] == "unavailable"
    assert row["last_error_code"] == "provider_unavailable"
    assert row["last_success_at"] is not None
    assert event["status"] == "unavailable"
    assert "ghp_" not in str(event)
    assert "ghp_" not in str(audit_details)
    assert "ghp_" not in caplog.text


def test_only_the_owner_can_link_or_unlink_an_eligible_output(
    app_factory: AppFactory, database: Engine, people: dict[str, Any]
) -> None:
    provider = StubRepositoryProvider(metadata())
    work_id = approved_work(app_factory)
    owner = actor(app_factory, "researcher", provider)
    software = add_output(owner, work_id)
    article = add_output(owner, work_id, "ARTICLE")
    coordinator = actor(app_factory, "coordinator", provider)

    refused = coordinator.client.post(
        f"{API}/research-outputs/{software['id']}/repositories",
        json={"repository_url": "https://github.com/researchmap/sensor-firmware"},
        headers=csrf(coordinator.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert refused.status_code == 403
    assert error_without_request_id(refused)["code"] == "repository_link_not_permitted"

    ineligible = owner.client.post(
        f"{API}/research-outputs/{article['id']}/repositories",
        json={"repository_url": "https://github.com/researchmap/paper"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert ineligible.status_code == 409
    assert error_without_request_id(ineligible)["code"] == "repository_output_ineligible"

    created = owner.client.post(
        f"{API}/research-outputs/{software['id']}/repositories",
        json={"repository_url": "https://github.com/researchmap/sensor-firmware"},
        headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert created.status_code == 201
    link = body(created)

    visible = coordinator.client.get(f"{API}/research-outputs/{software['id']}/repository-link")
    assert visible.status_code == 200
    assert body(visible)["can_manage"] is False
    denied_sync = coordinator.client.post(
        f"{API}/repository-links/{link['id']}/sync", headers=csrf(coordinator.me)
    )
    assert denied_sync.status_code == 403
    denied = coordinator.client.delete(
        f"{API}/repository-links/{link['id']}", headers=csrf(coordinator.me)
    )
    assert denied.status_code == 403

    owner.act_as("supervisor")
    wrong_role = owner.client.post(
        f"{API}/repository-links/{link['id']}/sync", headers=csrf(owner.me)
    )
    assert wrong_role.status_code == 404
    assert provider.calls == []

    owner.act_as("researcher")
    removed = owner.client.delete(f"{API}/repository-links/{link['id']}", headers=csrf(owner.me))
    assert removed.status_code == 204
    missing = body(owner.client.get(f"{API}/research-outputs/{software['id']}/repository-link"))
    assert missing == {
        "research_output_id": software["id"],
        "can_manage": True,
        "link": None,
    }
    with database.connect() as connection:
        assert connection.execute(text("SELECT count(*) FROM repository_links")).scalar_one() == 0
