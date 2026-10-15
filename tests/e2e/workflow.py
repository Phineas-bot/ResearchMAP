"""Workflow steps shared by the seed and the journeys, each one request a person makes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from tests.e2e.client import JourneyError, Session, wait

PUBLIC_FIELDS = ["TITLE", "PUBLIC_SUMMARY", "RESEARCH_TYPE", "OUTPUT_TYPE", "FACULTY", "DEPARTMENT"]
MAIN_OUTPUTS = ("THESIS", "DISSERTATION", "ARTICLE")
RIGHTS = "The research team owns this work and permits its release by the university."


def revision(session: Session, work_id: str) -> int:
    return int(session.get(f"/research-works/{work_id}/workflow")["revision"])


def move(session: Session, work_id: str, action: str, comment: str | None = None) -> None:
    body: dict[str, Any] = {"action": action, "workflow_revision": revision(session, work_id)}
    if comment:
        body["comment"] = comment
    session.post(f"/research-works/{work_id}/transitions", body, 201, what=action)


def assign(coordinator: Session, work_id: str, role: str, user_id: str) -> None:
    team = coordinator.get(f"/research-works/{work_id}/team")
    coordinator.post(
        f"/research-works/{work_id}/assignments",
        {"role": role, "user_id": user_id, "team_revision": team["team_revision"]},
        201,
        what=f"assign {role}",
    )


def upload(owner: Session, work_id: str, filename: str, content: bytes) -> dict[str, Any]:
    """Upload a file to the work's open deliverable and wait for a clean scan."""

    def open_submission() -> str | None:
        items = owner.get(f"/research-works/{work_id}/submissions").get("items", [])
        return next((item["id"] for item in items if item.get("can_upload")), None)

    submission = wait("an open deliverable", open_submission)
    version = owner.upload(f"/submissions/{submission}/versions", filename, content, 201)
    wait(
        f"a clean scan of {filename}",
        lambda: owner.get(f"/submission-versions/{version['id']}")["scan_status"] == "CLEAN",
    )
    return version


def submit(owner: Session, work_id: str, version: dict[str, Any], action: str) -> None:
    owner.post(
        f"/submissions/{version['submission_id']}/submit",
        {
            "submission_version_id": version["id"],
            "action": action,
            "workflow_revision": revision(owner, work_id),
        },
        201,
        what=action,
    )


def review(session: Session, work_id: str, outcome: str, rationale: str) -> None:
    """Decide the open review case of this work's current workflow step."""
    current = revision(session, work_id)

    def case() -> dict[str, Any] | None:
        items = session.get("/submission-reviews").get("items", [])
        return next(
            (
                item
                for item in items
                if item["research_work"]["id"] == work_id
                and item["workflow"]["revision"] == current
                and item.get("can_decide")
            ),
            None,
        )

    found = wait(f"a review case for {session.email}", case)
    session.post(
        f"/submission-reviews/{found['id']}/decisions",
        {"outcome": outcome, "rationale": rationale, "workflow_revision": current},
        201,
        what=f"review {outcome}",
    )


def classify(
    owner: Session,
    supervisor: Session | None,
    work_id: str,
    area_id: str,
    technology_id: str,
) -> None:
    """RM-101: a technology is verified when proposed; the assigned supervisor verifies
    the research area."""
    owner.post(
        f"/research-works/{work_id}/classifications",
        {"kind": "technologies", "term_id": technology_id},
        201,
    )
    entry = owner.post(
        f"/research-works/{work_id}/classifications",
        {"kind": "research-areas", "term_id": area_id},
        201,
    )
    if supervisor is not None:
        supervisor.post(
            f"/research-works/{work_id}/classifications/research-areas/{entry['id']}/decision",
            {"decision": "VERIFY", "note": "Matches the approved scope."},
            200,
            201,
        )


def request_publication(
    owner: Session,
    work_id: str,
    *,
    title: str,
    summary: str,
    output_type: str | None = None,
    full_text: dict[str, Any] | None = None,
    embargo_days: int | None = None,
) -> dict[str, Any]:
    """Add an output and request its publication with every public field."""
    allowed = owner.get(f"/research-works/{work_id}/outputs")["allowed_types"]
    if output_type is None:
        # The main document of the work: a thesis, dissertation or article.
        output_type = next(kind for kind in (*MAIN_OUTPUTS, *allowed) if kind in allowed)
    elif output_type not in allowed:
        raise JourneyError(f"{output_type} is not an allowed output type here: {allowed}")
    output = owner.post(
        f"/research-works/{work_id}/outputs",
        {"output_type": output_type, "title": title, "description": summary},
        201,
    )
    options = owner.get(f"/research-outputs/{output['id']}/publication-options")
    embargo: dict[str, Any] = {"scope": "NONE", "until": None}
    if embargo_days is not None:
        until = datetime.now(UTC) + timedelta(days=embargo_days)
        embargo = {"scope": "ALL_CONTENT", "until": until.isoformat().replace("+00:00", "Z")}
    return owner.post(
        f"/research-outputs/{output['id']}/publication-requests",
        {
            "metadata_fields": PUBLIC_FIELDS,
            "public_summary": summary,
            "rights_basis": RIGHTS,
            "full_text_permission": full_text is not None,
            "source_submission_version_id": None if full_text is None else full_text["id"],
            "embargo": embargo,
            "author_user_ids": [author["id"] for author in options["authors"]],
            "research_area_ids": [area["id"] for area in options["research_areas"]],
        },
        201,
        what=f"request publication of {title}",
    )


def decide_publication(dean: Session, request_id: str, outcome: str, rationale: str) -> Any:
    return dean.post(
        f"/publication-requests/{request_id}/decisions",
        {"outcome": outcome, "rationale": rationale},
        201,
        what=f"publication {outcome}",
    )
