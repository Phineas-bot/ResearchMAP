"""Public research access from approved PublicationRecords only (RM-071)."""

import hashlib
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from api_support import API, body, csrf
from conftest import AppFactory
from research_support import Actor, approved_work, grant, person, science
from sqlalchemy import Engine, select, text
from sqlalchemy.exc import DBAPIError
from test_publication import add_output, complete, request_publication

from app.documents_submissions.requirements import materialize
from app.documents_submissions.storage import SubmissionFileStore
from app.documents_submissions.tables import (
    submission_version_scans,
    submission_versions,
    submissions,
)
from app.identity.public import utc_now
from app.publication.embargo import release_due_embargoes

pytestmark = pytest.mark.postgres

PDF = b"%PDF-1.7\n% approved public report\n1 0 obj << >> endobj\n%%EOF\n"


def dean(app_factory: AppFactory, database: Engine, people: dict[str, UUID]) -> Actor:
    grant(
        app_factory, people["mathematician"], "faculty_administrator", faculty_id=science(database)
    )
    return Actor(app_factory(), "mathematician").act_as("faculty_administrator")


def decide(reviewer: Actor, request_id: str, outcome: str = "APPROVED") -> Any:
    response = reviewer.client.post(
        f"{API}/publication-requests/{request_id}/decisions",
        json={"outcome": outcome, "rationale": "Rights and eligibility evidence were checked."},
        headers=csrf(reviewer.me) | {"Idempotency-Key": uuid4().hex},
    )
    assert response.status_code == 201, response.text
    return body(response)


def verified_area(database: Engine, work_id: str, name: str, *, verified: bool = True) -> str:
    area_id, link_id = uuid4(), uuid4()
    now = utc_now()
    with database.begin() as connection:
        validator = connection.execute(
            text("SELECT id FROM users WHERE email = 'coordinator@researchmap.test'")
        ).scalar_one()
        connection.execute(
            text(
                "INSERT INTO research_areas (id, code, name, active, created_at) "
                "VALUES (:id, :code, :name, true, :now)"
            ),
            {"id": area_id, "code": f"AREA-{area_id.hex[:8]}", "name": name, "now": now},
        )
        connection.execute(
            text(
                "INSERT INTO research_work_areas (id, research_work_id, research_area_id, "
                "source_type, source_record_id, validation_state, validated_by, validated_at, "
                "created_at) VALUES (:id, :work, :area, 'PROPOSAL', :source, :state, "
                ":validator, :validated_at, :now)"
            ),
            {
                "id": link_id,
                "work": work_id,
                "area": area_id,
                "source": uuid4(),
                "state": "VERIFIED" if verified else "UNVERIFIED",
                "validator": validator if verified else None,
                "validated_at": now if verified else None,
                "now": now,
            },
        )
    return str(area_id)


def co_researcher(
    app_factory: AppFactory, database: Engine, work_id: str, lead: UUID, *, ended: bool = False
) -> UUID:
    local = f"co{uuid4().hex[:8]}"
    user_id = person(app_factory, local, f"Cleo {local}", [])
    now = utc_now()
    with database.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO research_participants (id, research_work_id, user_id, "
                "contribution_role, started_at, added_by, ended_at, ended_by, end_reason) "
                "VALUES (:id, :work, :user, 'co_researcher', :now, :lead, :ended_at, "
                ":ended_by, :reason)"
            ),
            {
                "id": uuid4(),
                "work": work_id,
                "user": user_id,
                "now": now,
                "lead": lead,
                "ended_at": now if ended else None,
                "ended_by": lead if ended else None,
                "reason": "Left the team." if ended else None,
            },
        )
    return user_id


def stored_version(
    database: Engine, store: SubmissionFileStore, work_id: str, uploader: UUID, content: bytes
) -> str:
    version_id, storage_id = uuid4(), uuid4().hex
    path = store.path(storage_id, "clean")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    now = utc_now()
    with database.begin() as connection:
        materialize(connection, UUID(work_id), now=now)
        submission_id = connection.execute(
            select(submissions.c.id)
            .where(submissions.c.research_work_id == UUID(work_id))
            .order_by(submissions.c.id)
            .limit(1)
        ).scalar_one()
        connection.execute(
            submission_versions.insert().values(
                id=version_id,
                submission_id=submission_id,
                version_number=1,
                storage_id=storage_id,
                original_filename="Rui Researcher - confidential final thesis.pdf",
                media_type="application/pdf",
                size_bytes=len(content),
                sha256=hashlib.sha256(content).hexdigest(),
                uploaded_by=uploader,
                uploaded_at=now,
                idempotency_key=uuid4().hex,
            )
        )
        connection.execute(
            submission_version_scans.insert().values(
                submission_version_id=version_id,
                status="CLEAN",
                scanner="test",
                scanner_version="1",
                finding=None,
                scanned_at=now,
            )
        )
    return str(version_id)


def published(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    *,
    title: str = "Campus occupancy dataset",
    reviewer: Actor | None = None,
    **request: Any,
) -> dict[str, Any]:
    """An approved publication; returns ids and the decision result."""
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id, title=title)
    complete(database, work_id)
    prepare = request.pop("prepare", None)
    if prepare is not None:
        request.update(prepare(work_id))
    requested = request_publication(owner, output_id, **request)
    assert requested.status_code == 201, requested.text
    reviewer = reviewer or dean(app_factory, database, people)
    result = decide(reviewer, body(requested)["id"])
    return {
        "owner": owner,
        "dean": reviewer,
        "work_id": work_id,
        "output_id": output_id,
        "request": body(requested),
        "record": result["publication_record"],
    }


def public_get(app_factory: AppFactory, path: str) -> Any:
    """An anonymous visitor: a fresh client that never signs in."""
    return app_factory().get(f"{API}/public{path}")


def test_public_search_and_detail_expose_only_the_approved_snapshot(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    lead = people["researcher"]
    ids: dict[str, Any] = {}

    def prepare(work_id: str) -> dict[str, Any]:
        coauthor = co_researcher(app_factory, database, work_id, lead)
        area = verified_area(database, work_id, "Building energy")
        ids.update(coauthor=coauthor, area=area)
        return {"author_user_ids": [str(lead), str(coauthor)], "research_area_ids": [area]}

    case = published(app_factory, database, people, prepare=prepare)
    record = case["record"]
    assert record["authors"] == ["Rui Researcher", f"Cleo {_local(database, ids['coauthor'])}"]
    assert record["research_areas"] == ["Building energy"]

    found = public_get(app_factory, "/research?q=occupancy")
    detail = public_get(app_factory, f"/research/{record['public_identifier']}")

    assert found.status_code == 200, found.text
    assert detail.status_code == 200, detail.text
    expected = {
        "identifier": record["public_identifier"],
        "title": "Campus occupancy dataset",
        "public_summary": "An approved dataset describing campus occupancy patterns.",
        "research_type": "BSC_PROJECT",
        "output_type": "DATASET",
        "faculty": "Faculty of Science",
        "department": "Computer Science",
        "authors": record["authors"],
        "research_areas": ["Building energy"],
        "published_on": record["created_at"][:10],
        "full_text": {"available": False, "media_type": None, "available_from": None},
    }
    assert body(detail) == expected
    assert body(found) == {"items": [expected], "total": 1, "page": 1, "page_size": 20}
    for response in (found, detail):
        assert response.headers["cache-control"] == "no-store"
        # No internal identifier, rights text, rationale or private file name leaks.
        for secret in (
            case["work_id"],
            case["output_id"],
            case["request"]["id"],
            record["id"],
            str(lead),
            str(ids["coauthor"]),
            ids["area"],
            "owns this dataset",
            "Rights and eligibility evidence",
            "rui@",
            "researchmap.test",
        ):
            assert secret not in response.text

    for query, total in (
        ("BUILDING", 1),
        ("Rui", 1),
        ("Computer Science", 1),
        ("%", 0),
        ("nothing-like-this", 0),
    ):
        assert body(public_get(app_factory, f"/research?q={query}"))["total"] == total, query
    assert body(public_get(app_factory, "/research?area=Building energy"))["total"] == 1
    assert body(public_get(app_factory, "/research?author=Rui Researcher"))["total"] == 1
    assert body(public_get(app_factory, "/research?author=Rui"))["total"] == 0
    assert body(public_get(app_factory, "/research-areas")) == {
        "items": [{"name": "Building energy", "count": 1}]
    }


def _local(database: Engine, user_id: UUID) -> str:
    with database.connect() as connection:
        email = connection.execute(
            text("SELECT email FROM users WHERE id = :id"), {"id": user_id}
        ).scalar_one()
    return str(email).split("@")[0]


def test_authors_and_areas_must_be_eligible_and_are_frozen_in_the_request(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    lead = people["researcher"]
    owner = Actor(app_factory(), "researcher")
    work_id = approved_work(app_factory)
    output_id = add_output(owner, work_id)
    complete(database, work_id)
    coauthor = co_researcher(app_factory, database, work_id, lead)
    former = co_researcher(app_factory, database, work_id, lead, ended=True)
    verified = verified_area(database, work_id, "Building energy")
    unverified = verified_area(database, work_id, "Unreviewed topic", verified=False)

    options = owner.client.get(f"{API}/research-outputs/{output_id}/publication-options")
    assert options.status_code == 200, options.text
    assert [author["id"] for author in body(options)["authors"]] == [str(lead), str(coauthor)]
    assert body(options)["authors"][0]["contribution_role"] == "lead"
    assert body(options)["research_areas"] == [{"id": verified, "name": "Building energy"}]
    outsider = Actor(app_factory(), "mathematician")
    hidden = outsider.client.get(f"{API}/research-outputs/{output_id}/publication-options")
    assert hidden.status_code == 404

    invalid: list[tuple[dict[str, Any], str]] = [
        ({"author_user_ids": [str(people["mathematician"])]}, "body.author_user_ids"),
        ({"author_user_ids": [str(former)]}, "body.author_user_ids"),
        ({"author_user_ids": [str(lead), str(lead)]}, "body.author_user_ids"),
        ({"research_area_ids": [unverified]}, "body.research_area_ids"),
        ({"research_area_ids": [str(uuid4())]}, "body.research_area_ids"),
    ]
    for overrides, field in invalid:
        rejected = request_publication(owner, output_id, **overrides)
        assert rejected.status_code == 422, rejected.text
        assert body(rejected)["error"]["code"] == "publication_request_invalid"
        assert body(rejected)["error"]["details"]["field_errors"][0]["field"] == field

    key = uuid4().hex
    selection = {"author_user_ids": [str(coauthor), str(lead)], "research_area_ids": [verified]}
    created = request_publication(owner, output_id, key=key, **selection)
    assert created.status_code == 201, created.text
    request = body(created)
    assert [author["id"] for author in request["authors"]] == [str(coauthor), str(lead)]
    assert request["research_areas"] == [{"id": verified, "name": "Building energy"}]
    # The same key with another selection is a different request.
    changed = request_publication(owner, output_id, key=key, author_user_ids=[str(lead)])
    assert changed.status_code == 409
    assert body(changed)["error"]["code"] == "idempotency_key_reused"

    # The snapshot is what the Dean approves, even if the team changes afterwards.
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE research_participants SET ended_at = now(), ended_by = :lead, "
                "end_reason = 'Moved to another project.' "
                "WHERE user_id = :user AND research_work_id = :work"
            ),
            {"lead": lead, "user": coauthor, "work": work_id},
        )
    result = decide(dean(app_factory, database, people), request["id"])
    assert result["publication_record"]["authors"][1] == "Rui Researcher"
    assert len(result["publication_record"]["authors"]) == 2


def test_unapproved_and_unselected_research_stays_private(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    reviewer = dean(app_factory, database, people)
    minimal = published(
        app_factory,
        database,
        people,
        reviewer=reviewer,
        title="Minimal record",
        metadata_fields=["TITLE"],
        public_summary=None,
    )
    owner = Actor(app_factory(), "researcher")
    pending_work = approved_work(app_factory)
    pending_output = add_output(owner, pending_work, title="Pending occupancy study")
    complete(database, pending_work)
    assert request_publication(owner, pending_output).status_code == 201
    rejected_work = approved_work(app_factory)
    rejected_output = add_output(owner, rejected_work, title="Rejected occupancy study")
    complete(database, rejected_work)
    rejected = request_publication(owner, rejected_output)
    decide(reviewer, body(rejected)["id"], "REJECTED")

    listing = body(public_get(app_factory, "/research"))
    assert listing["total"] == 1
    [item] = listing["items"]
    assert item["title"] == "Minimal record"
    for field in ("public_summary", "research_type", "output_type", "faculty", "department"):
        assert item[field] is None
    assert item["authors"] == [] and item["research_areas"] == []
    assert body(public_get(app_factory, "/research?q=Pending"))["total"] == 0
    assert body(public_get(app_factory, "/research?q=Rejected"))["total"] == 0
    assert body(public_get(app_factory, "/research?q=Computer"))["total"] == 0
    assert body(public_get(app_factory, "/research-areas")) == {"items": []}

    unknown = public_get(app_factory, f"/research/RM-{uuid4().hex.upper()}")
    malformed = public_get(app_factory, f"/research/{minimal['record']['id']}")
    no_file = public_get(
        app_factory, f"/research/{minimal['record']['public_identifier']}/full-text"
    )
    assert unknown.status_code == 404
    assert malformed.status_code in {404, 422}
    assert no_file.status_code == 404
    assert app_factory().post(f"{API}/public/research").status_code == 405


def test_all_content_embargo_hides_everything_until_an_audited_release(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    until = (utc_now() + timedelta(days=30)).replace(microsecond=0)
    case = published(
        app_factory,
        database,
        people,
        title="Embargoed occupancy study",
        embargo={"scope": "ALL_CONTENT", "until": until.isoformat()},
    )
    identifier = case["record"]["public_identifier"]

    assert body(public_get(app_factory, "/research"))["total"] == 0
    assert public_get(app_factory, f"/research/{identifier}").status_code == 404

    # Not yet due: nothing is released.
    assert release_due_embargoes(database, now=until - timedelta(seconds=1)) == 0
    assert public_get(app_factory, f"/research/{identifier}").status_code == 404

    released_at = until + timedelta(minutes=5)
    assert release_due_embargoes(database, now=released_at) == 1
    assert release_due_embargoes(database, now=released_at + timedelta(minutes=1)) == 0

    detail = public_get(app_factory, f"/research/{identifier}")
    assert detail.status_code == 200, detail.text
    assert body(detail)["published_on"] == released_at.date().isoformat()
    assert body(public_get(app_factory, "/research"))["total"] == 1
    with database.connect() as connection:
        audit = connection.execute(
            text(
                "SELECT actor_user_id, actor_role, details FROM audit_records "
                "WHERE action = 'publication.embargo_released' AND resource_id = :id"
            ),
            {"id": case["record"]["id"]},
        ).one()
        events = connection.execute(
            text(
                "SELECT count(*) FROM outbox_events WHERE event_type = "
                "'PUBLICATION_EMBARGO_RELEASED' AND aggregate_id = :id"
            ),
            {"id": case["record"]["id"]},
        ).scalar_one()
    assert audit.actor_user_id is None and audit.actor_role == "system"
    assert audit.details["embargo_scope"] == "ALL_CONTENT"
    assert events == 1


def test_full_text_embargo_releases_metadata_but_withholds_the_file(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    until = (utc_now() + timedelta(days=10)).replace(microsecond=0)

    def prepare(work_id: str) -> dict[str, Any]:
        version = stored_version(database, submission_store, work_id, people["researcher"], PDF)
        return {"full_text_permission": True, "source_submission_version_id": version}

    case = published(
        app_factory,
        database,
        people,
        prepare=prepare,
        embargo={"scope": "FULL_TEXT", "until": until.isoformat()},
    )
    identifier = case["record"]["public_identifier"]

    detail = public_get(app_factory, f"/research/{identifier}")
    assert detail.status_code == 200, detail.text
    assert body(detail)["full_text"] == {
        "available": False,
        "media_type": None,
        "available_from": until.astimezone(UTC).isoformat().replace("+00:00", "Z"),
    }
    assert public_get(app_factory, f"/research/{identifier}/full-text").status_code == 404

    assert release_due_embargoes(database, now=until + timedelta(seconds=1)) == 1
    assert body(public_get(app_factory, f"/research/{identifier}"))["full_text"] == {
        "available": True,
        "media_type": "application/pdf",
        "available_from": None,
    }
    download = public_get(app_factory, f"/research/{identifier}/full-text")
    assert download.status_code == 200, download.text
    assert download.content == PDF
    assert download.headers["content-type"] == "application/pdf"
    assert download.headers["content-disposition"] == f'attachment; filename="{identifier}.pdf"'
    assert download.headers["x-content-type-options"] == "nosniff"
    assert download.headers["cache-control"] == "no-store"
    assert "confidential" not in download.headers["content-disposition"]


def test_withdrawal_removes_public_access_at_once_and_keeps_history(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    def prepare(work_id: str) -> dict[str, Any]:
        version = stored_version(database, submission_store, work_id, people["researcher"], PDF)
        return {"full_text_permission": True, "source_submission_version_id": version}

    case = published(app_factory, database, people, prepare=prepare)
    record_id, identifier = case["record"]["id"], case["record"]["public_identifier"]
    assert public_get(app_factory, f"/research/{identifier}/full-text").status_code == 200

    url = f"{API}/publication-records/{record_id}/withdrawals"
    payload = {"rationale": "The rights holder revoked permission for public release."}
    owner: Actor = case["owner"]
    denied = owner.client.post(
        url, json=payload, headers=csrf(owner.me) | {"Idempotency-Key": uuid4().hex}
    )
    assert denied.status_code == 404
    short = case["dean"].client.post(
        url, json={"rationale": "No."}, headers=csrf(case["dean"].me) | {"Idempotency-Key": "k" * 9}
    )
    assert short.status_code == 422

    key = uuid4().hex
    reviewer: Actor = case["dean"]
    withdrawn = reviewer.client.post(
        url, json=payload, headers=csrf(reviewer.me) | {"Idempotency-Key": key}
    )
    retried = reviewer.client.post(
        url, json=payload, headers=csrf(reviewer.me) | {"Idempotency-Key": key}
    )
    other = reviewer.client.post(
        url,
        json={"rationale": "A different reason for the same withdrawal."},
        headers=csrf(reviewer.me) | {"Idempotency-Key": uuid4().hex},
    )

    assert withdrawn.status_code == 201, withdrawn.text
    assert retried.status_code == 200 and body(retried) == body(withdrawn)
    assert other.status_code == 409
    assert body(other)["error"]["code"] == "publication_already_withdrawn"
    withdrawal = body(withdrawn)["publication_record"]["withdrawal"]
    assert withdrawal["rationale"] == payload["rationale"]
    assert withdrawal["withdrawn_by"]["display_name"] == "Mia Math"

    assert body(public_get(app_factory, "/research"))["total"] == 0
    assert public_get(app_factory, f"/research/{identifier}").status_code == 404
    assert public_get(app_factory, f"/research/{identifier}/full-text").status_code == 404
    # A withdrawn record is never released by a later embargo sweep.
    assert release_due_embargoes(database, now=datetime.now(UTC) + timedelta(days=400)) == 0

    request_view = reviewer.client.get(f"{API}/publication-requests/{case['request']['id']}")
    assert (
        body(request_view)["publication_record"]["withdrawal"]["rationale"]
        == (payload["rationale"])
    )
    with database.connect() as connection:
        kept = connection.execute(
            text("SELECT count(*) FROM publication_records WHERE id = :id"), {"id": record_id}
        ).scalar_one()
        audit = connection.execute(
            text(
                "SELECT count(*) FROM audit_records "
                "WHERE action = 'publication.withdrawn' AND resource_id = :id"
            ),
            {"id": record_id},
        ).scalar_one()
        event = connection.execute(
            text(
                "SELECT payload FROM outbox_events "
                "WHERE event_type = 'PUBLICATION_WITHDRAWN' AND aggregate_id = :id"
            ),
            {"id": record_id},
        ).scalar_one()
    assert (kept, audit) == (1, 1)
    assert "rationale" not in event and payload["rationale"] not in str(event)
    with pytest.raises(DBAPIError), database.begin() as connection:
        connection.execute(text("DELETE FROM publication_withdrawals"))


def test_a_tampered_public_file_is_never_served(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    stored: dict[str, str] = {}

    def prepare(work_id: str) -> dict[str, Any]:
        version = stored_version(database, submission_store, work_id, people["researcher"], PDF)
        stored["version"] = version
        return {"full_text_permission": True, "source_submission_version_id": version}

    case = published(app_factory, database, people, prepare=prepare)
    with database.connect() as connection:
        storage_id = connection.execute(
            text("SELECT storage_id FROM submission_versions WHERE id = :id"),
            {"id": stored["version"]},
        ).scalar_one()
    submission_store.path(storage_id, "clean").write_bytes(PDF + b"tampered")

    response = public_get(app_factory, f"/research/{case['record']['public_identifier']}/full-text")

    assert response.status_code == 500
    assert body(response)["error"]["code"] == "stored_file_integrity_failed"
    assert "tampered" not in response.text


def test_public_read_path_uses_only_the_publication_projection() -> None:
    """ADR-012: public endpoints cannot import internal tables or another module's data."""
    import ast
    from pathlib import Path

    package = Path(__file__).resolve().parents[1] / "app" / "publication"
    allowed = {
        "app.publication.embargo",
        "app.publication.portal",
        "app.publication.tables",
        "app.documents_submissions.public",  # checksum-verified file bytes only
        "app.identity.public",  # the database engine dependency only
        "app.system.problems",
    }
    for name in ("portal.py", "public_routes.py"):
        tree = ast.parse((package / name).read_text(encoding="utf-8"))
        imported = {
            node.module
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app.")
        }
        assert imported <= allowed, (name, imported - allowed)
    routes = (package / "public_routes.py").read_text(encoding="utf-8")
    for forbidden in ("require_principal", "Principal", "csrf", "original_filename"):
        assert forbidden not in routes
