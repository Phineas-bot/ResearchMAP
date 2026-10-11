"""Users connect their own agents through MCP and OAuth (RM-098, ADR-016)."""

import base64
import hashlib
import json
import logging
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import anyio
import pytest
from agent_support import (
    RESOURCE,
    Agent,
    agent_client,
    authorize,
    call,
    connect,
    consent,
    exchange,
    mcp,
    pkce,
    register,
    tools,
)
from agent_support import person as signed_in
from api_support import API, body, csrf, current_semester, role_assignment
from conftest import AppFactory
from fastapi.testclient import TestClient
from research_support import Actor, approved_work, moved, person, science
from sqlalchemy import Engine, text
from starlette.requests import Request
from submission_support import open_submission, pdf_bytes, scan, uploaded

from app.agents.dispatch import ApiResponse, call_api
from app.agents.settings import AgentAccessSettings
from app.documents_submissions.jobs import submission_outbox_handlers
from app.documents_submissions.storage import SubmissionFileStore
from app.identity.public import AGENT_REQUEST_SCOPE_KEY, AgentRequest, authenticated_principal
from app.organization.public import find_department_id
from app.system.problems import ApplicationProblem
from app.system.work import relay_outbox

pytestmark = pytest.mark.postgres

MATRIX = Path(__file__).resolve().parents[2] / "tests" / "security" / "authorization-matrix.json"


def connection_id(database: Engine, user_id: UUID) -> UUID:
    with database.connect() as connection:
        return connection.execute(
            text(
                "SELECT id FROM agent_connections WHERE user_id = :user "
                "ORDER BY created_at DESC LIMIT 1"
            ),
            {"user": user_id},
        ).scalar_one()


def audits(database: Engine, action: str) -> list[Any]:
    with database.connect() as connection:
        return list(
            connection.execute(
                text(
                    "SELECT actor_user_id, actor_role, resource_id, details, agent_connection_id "
                    "FROM audit_records WHERE action = :action ORDER BY occurred_at"
                ),
                {"action": action},
            )
        )


def payload(result: dict[str, Any]) -> Any:
    """A tool result's JSON, as the API returned it."""
    return json.loads(result["content"][0]["text"])


def submitted_proposal(author: Actor, title: str) -> dict[str, Any]:
    created = author.client.post(
        f"{API}/proposals",
        json={
            "research_type": "BSC_PROJECT",
            "semester_id": current_semester(author.client),
            "title": title,
            "abstract": "Campus buildings use most of the university's energy.",
            "keywords": ["energy demand"],
            "methodology_summary": "Six-week deployment of 40 sensor nodes.",
        },
        headers=csrf(author.me),
    )
    assert created.status_code == 201, created.text
    proposal = body(created)
    submitted = author.client.post(
        f"{API}/proposals/{proposal['id']}/submit",
        json={"base_version_number": 1},
        headers=csrf(author.me),
    )
    assert submitted.status_code == 200, submitted.text
    return proposal


def forged(
    client: TestClient, request: AgentRequest, json_body: dict[str, Any] | None = None
) -> ApiResponse:
    """An agent request sent straight through the application, without any tool."""
    headers = {"accept": "application/json"}
    data = b""
    if json_body is not None:
        headers["content-type"] = "application/json"
        data = json.dumps(json_body).encode()
    return anyio.run(partial(call_api, client.app, request, headers=headers, body=data))


# --- Connecting, reading and writing --------------------------------------------------------


def test_a_researcher_connects_an_agent_that_reads_and_writes_as_them(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    semester = current_semester(researcher.client)
    agent = connect(app_factory, researcher)
    assert agent.scope == "researchmap.read researchmap.write"
    with agent.client:
        listed = tools(agent)
        assert {"create_proposal", "search_research", "get_prepared_action"} <= listed.keys()
        me = call(agent, "get_me")
        assert me["isError"] is False
        assert me["structuredContent"]["user"]["email"] == "researcher@researchmap.test"
        assert me["structuredContent"]["active_role"]["role_code"] == "researcher"
        assert me["structuredContent"]["csrf_token"] == "[hidden]"

        created = call(
            agent,
            "create_proposal",
            {
                "body": {
                    "research_type": "BSC_PROJECT",
                    "semester_id": semester,
                    "title": "Drafted through an agent",
                    "abstract": "Occupancy-aware heating for teaching buildings.",
                    "keywords": ["heating"],
                    "methodology_summary": "A six-week pilot.",
                }
            },
        )
        assert created["isError"] is False, created
        proposal_id = created["structuredContent"]["id"]
        submitted = call(
            agent,
            "submit_proposal",
            {"proposal_id": proposal_id, "body": {"base_version_number": 1}},
        )
        assert submitted["isError"] is False, submitted

    # The researcher finds it in ResearchMAP, as their own work.
    in_browser = body(researcher.client.get(f"{API}/proposals"))
    assert proposal_id in {item["id"] for item in in_browser["items"]}
    connection = connection_id(database, people["researcher"])
    # Every record the agent caused says so, with the connection.
    [created_record] = [
        row for row in audits(database, "proposal.created") if row.resource_id == UUID(proposal_id)
    ]
    assert created_record.actor_user_id == people["researcher"]
    assert created_record.agent_connection_id == connection
    calls = audits(database, "agent.tool_called")
    assert [row.details["tool"] for row in calls] == [
        "get_me",
        "create_proposal",
        "submit_proposal",
    ]
    assert {row.agent_connection_id for row in calls} == {connection}
    # The audit screen shows it as done through an agent.
    person(app_factory, "ari", "Ari", [{"role_code": "research_administrator"}])
    auditor = Actor(app_factory(), "ari")
    found = auditor.client.get(f"{API}/audit-records", params={"action": "proposal.created"})
    assert [item["via_agent"] for item in body(found)["items"]] == [True]


# The RM-092 matrix's read actions, as the tool and the API request behind it.
MATRIX_READS: dict[str, tuple[str, str]] = {
    "research_work.participate": ("get_workflow", "/research-works/{work}/workflow"),
    "submission.review": ("list_review_cases", "/submission-reviews"),
    "coverage.governance_read": ("get_coverage", "/analytics/coverage?dimension=department"),
    "user_profile.scoped_read": ("get_user_profile", "/users/{owner}"),
    "identity.administer": ("list_users", "/admin/users"),
    "taxonomy.curate": ("list_taxonomy_terms", "/admin/taxonomy/research-areas"),
    "audit.governance_search": ("search_audit_records", "/audit-records"),
    "notification.own_read": ("list_notifications", "/notifications"),
    "research_search.scoped_query": ("search_research", "/research-search?q=energy"),
    "submission_file.download": ("download_submission_file", "/submission-versions/{version}/file"),
    "public_record.read": ("search_public_research", "/public/research"),
}


def _arguments(tool: str, work: str, owner: UUID, version: str) -> dict[str, Any]:
    return {
        "get_workflow": {"research_work_id": work},
        "get_coverage": {"dimension": "department"},
        "get_user_profile": {"user_id": str(owner)},
        "list_taxonomy_terms": {"kind": "research-areas"},
        "search_research": {"q": "energy"},
        "download_submission_file": {"version_id": version},
    }.get(tool, {})


# Each answer's own request id and the moment it was computed.
VOLATILE = frozenset({"request_id", "as_of"})


def _stable(value: Any) -> Any:
    if isinstance(value, dict):
        return {key: _stable(item) for key, item in value.items() if key not in VOLATILE}
    if isinstance(value, list):
        return [_stable(item) for item in value]
    return value


def test_tools_answer_exactly_what_the_user_sees_in_each_role(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    """The RM-092 matrix's reads, mirrored: same person, same role, same answer."""
    if MATRIX.exists():  # Outside the repository in the backend-only test image.
        matrix = json.loads(MATRIX.read_text(encoding="utf-8"))
        assert MATRIX_READS.keys() <= {item["id"] for item in matrix["actions"]}
    with database.connect() as connection:
        cs = find_department_id(connection, science(database), "CS")
    grants = {
        "rex": [{"role_code": "supervisor", "department_id": str(cs)}],
        "dean": [{"role_code": "faculty_administrator", "faculty_id": str(science(database))}],
        "ari": [{"role_code": "research_administrator"}],
    }
    for local, granted in grants.items():
        person(app_factory, local, local.title(), granted)
    work = approved_work(app_factory)
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    owner = Actor(app_factory(), "researcher")
    moved(owner, work, "START_DRAFT_SUBMISSION", 0)
    version = uploaded(owner, open_submission(owner, work), pdf_bytes("Agent mirror draft"))
    scan(database, submission_store)

    roles = [
        ("researcher", "researcher"),
        ("researcher", "supervisor"),
        ("rex", "supervisor"),
        ("coordinator", "department_coordinator"),
        ("dean", "faculty_administrator"),
        ("ari", "research_administrator"),
        ("admin", "system_administrator"),
    ]
    allowed = 0
    for name, role_code in roles:
        browser = signed_in(app_factory, name, role_code)
        agent = connect(app_factory, browser, role_code=role_code)
        with agent.client:
            listed = tools(agent)
            for action, (tool, path) in MATRIX_READS.items():
                url = API + path.format(
                    work=work, owner=people["researcher"], version=version["id"]
                )
                seen = browser.client.get(url)
                result = call(
                    agent, tool, _arguments(tool, work, people["researcher"], version["id"])
                )
                where = f"{role_code}: {action}"
                if tool not in listed:
                    # Listed only when the role holds the capability the route requires.
                    assert seen.status_code == 403, where
                    assert payload(result)["error"]["code"] == "tool_not_available", where
                elif seen.status_code >= 400:
                    assert result["isError"] is True, where
                    got = payload(result)
                    assert got["status"] == seen.status_code, where
                    assert _stable(got["error"]) == _stable(seen.json()["error"]), where
                elif tool == "download_submission_file":
                    allowed += 1
                    blob = result["content"][1]["resource"]["blob"]
                    assert base64.b64decode(blob) == seen.content, where
                else:
                    allowed += 1
                    assert result["isError"] is False, where
                    assert _stable(payload(result)) == _stable(seen.json()), where
    assert allowed >= 25


def test_every_role_connects_and_manages_only_its_own_agents(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    """RM-092 matrix, agent.connect and agent.manage: any role, in its own session only."""
    with database.connect() as connection:
        cs = str(find_department_id(connection, science(database), "CS"))
    grants = {
        "rex": [{"role_code": "supervisor", "department_id": cs}],
        "dean": [{"role_code": "faculty_administrator", "faculty_id": str(science(database))}],
        "ari": [{"role_code": "research_administrator"}],
    }
    for local, granted in grants.items():
        person(app_factory, local, local.title(), granted)
    connect(app_factory, signed_in(app_factory, "mathematician", "researcher"))
    someone_elses = connection_id(database, people["mathematician"])
    roles = [
        ("researcher", "researcher"),
        ("researcher", "supervisor"),
        ("rex", "supervisor"),
        ("coordinator", "department_coordinator"),
        ("dean", "faculty_administrator"),
        ("ari", "research_administrator"),
        ("admin", "system_administrator"),
    ]
    for name, role_code in roles:
        actor = signed_in(app_factory, name, role_code)
        client = agent_client(app_factory)
        _, challenge = pkce()
        token = authorize(client, register(client), challenge)
        approved = actor.client.post(
            f"{API}/agent-authorizations/approve",
            json={"token": token, "role_assignment_id": role_assignment(actor.me, role_code)},
            headers=csrf(actor.me),
        )
        assert approved.status_code == 200, (role_code, approved.text)
        listed = actor.client.get(f"{API}/agent-connections")
        assert listed.status_code == 200, role_code
        assert someone_elses not in {UUID(item["id"]) for item in body(listed)["items"]}
        refused = actor.client.delete(
            f"{API}/agent-connections/{someone_elses}", headers=csrf(actor.me)
        )
        assert refused.status_code == 404, role_code
    anonymous = agent_client(app_factory)
    assert anonymous.get(f"{API}/agent-connections").status_code == 401
    unsigned = {"token": "rmq_" + "x" * 20, "role_assignment_id": str(uuid4())}
    assert anonymous.post(f"{API}/agent-authorizations/approve", json=unsigned).status_code == 401
    assert audits(database, "agent.connection_revoked") == []


# --- Decisions: prepared by the agent, run only when the user confirms ----------------------


def test_decisions_are_prepared_and_run_only_when_the_user_confirms(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    proposal = submitted_proposal(researcher, "Needs a coordinator decision")
    version_id = proposal["current_revision"]["id"]
    coordinator = signed_in(app_factory, "coordinator", "department_coordinator")
    agent = connect(app_factory, coordinator)
    decisions = f"{API}/proposals/{proposal['id']}/decisions"
    with agent.client:
        listed = tools(agent)
        assert "only prepared" in listed["decide_proposal"]["description"]
        assert listed["decide_proposal"]["annotations"]["readOnlyHint"] is False
        prepared = call(
            agent, "decide_proposal", {"version_id": version_id, "body": {"decision": "approve"}}
        )
        assert prepared["isError"] is False, prepared
        action = prepared["structuredContent"]
        assert action["status"] == "pending"
        assert action["confirm_url"] == (
            f"http://localhost/connected-agents/actions/{action['action_id']}"
        )

        # Nothing has happened yet.
        assert body(coordinator.client.get(decisions))["items"] == []
        waiting = body(coordinator.client.get(f"{API}/agent-actions"))["items"]
        assert [
            (item["tool"], item["values"], item["client_name"], item["role_code"])
            for item in waiting
        ] == [("decide_proposal", {"decision": "approve"}, "Test agent", "department_coordinator")]

        confirmed = coordinator.client.post(
            f"{API}/agent-actions/{action['action_id']}/confirm", headers=csrf(coordinator.me)
        )
        assert confirmed.status_code == 200, confirmed.text
        assert body(confirmed)["status"] == "completed"
        assert body(confirmed)["result_status"] == 201
        assert [item["decision"] for item in body(coordinator.client.get(decisions))["items"]] == [
            "approve"
        ]
        again = coordinator.client.post(
            f"{API}/agent-actions/{action['action_id']}/confirm", headers=csrf(coordinator.me)
        )
        assert again.status_code == 409
        assert again.json()["error"]["code"] == "agent_action_decided"

        status = call(agent, "get_prepared_action", {"action_id": action["action_id"]})
        assert status["structuredContent"]["status"] == "completed"
        assert status["structuredContent"]["result_status"] == 201

    connection = connection_id(database, people["coordinator"])
    [confirmation] = audits(database, "agent.action_confirmed")
    assert confirmation.actor_user_id == people["coordinator"]
    assert confirmation.details["tool"] == "decide_proposal"
    [finished] = audits(database, "agent.action_finished")
    assert finished.details["result_status"] == 201
    [decision] = audits(database, "proposal.decided")
    assert decision.actor_user_id == people["coordinator"]
    assert decision.agent_connection_id == connection
    # Every tool call is on record, prepared decisions as 202 Accepted.
    calls = [
        (row.details["tool"], row.details["status"])
        for row in audits(database, "agent.tool_called")
    ]
    assert calls == [("decide_proposal", 202), ("get_prepared_action", 200)]


def _confirmed_then_interrupted(
    app_factory: AppFactory, monkeypatch: pytest.MonkeyPatch, title: str
) -> tuple[Actor, Agent, str, str]:
    """A decision whose confirmed run took effect, but the server stopped before recording it."""
    researcher = signed_in(app_factory, "researcher", "researcher")
    proposal = submitted_proposal(researcher, title)
    coordinator = signed_in(app_factory, "coordinator", "department_coordinator")
    agent = connect(app_factory, coordinator)
    with agent.client:
        prepared = call(
            agent,
            "decide_proposal",
            {"version_id": proposal["current_revision"]["id"], "body": {"decision": "approve"}},
        )
    action = prepared["structuredContent"]["action_id"]

    def server_stopped(*args: object, **kwargs: object) -> None:
        raise RuntimeError("the server stopped")

    monkeypatch.setattr("app.agents.routes.finish_confirmed", server_stopped)
    with pytest.raises(RuntimeError):
        coordinator.client.post(
            f"{API}/agent-actions/{action}/confirm", headers=csrf(coordinator.me)
        )
    monkeypatch.undo()
    return coordinator, agent, action, f"{API}/proposals/{proposal['id']}/decisions"


def _lease_passes(database: Engine, action: str) -> None:
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE agent_actions SET run_started_at = now() - interval '10 minutes' "
                "WHERE id = :id"
            ),
            {"id": action},
        )


def test_an_interrupted_confirmation_runs_again_without_applying_twice(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, agent, action, decisions = _confirmed_then_interrupted(
        app_factory, monkeypatch, "Interrupted while running"
    )
    confirm = f"{API}/agent-actions/{action}/confirm"
    # The decision took effect, and the confirmation was recorded before it ran.
    assert len(body(coordinator.client.get(decisions))["items"]) == 1
    assert [row.details["attempt"] for row in audits(database, "agent.action_confirmed")] == [1]
    running = body(coordinator.client.get(f"{API}/agent-actions/{action}"))
    assert (running["status"], running["stalled"], running["can_confirm"]) == (
        "running",
        False,
        False,
    )
    busy = coordinator.client.post(confirm, headers=csrf(coordinator.me))
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "agent_action_running"
    declined = coordinator.client.post(
        f"{API}/agent-actions/{action}/decline", headers=csrf(coordinator.me)
    )
    assert declined.status_code == 409

    # Past the run lease it waits for its user, who confirms again: the same request,
    # which the API answers with the decision it already recorded.
    _lease_passes(database, action)
    stalled = body(coordinator.client.get(f"{API}/agent-actions/{action}"))
    assert (stalled["stalled"], stalled["can_confirm"], stalled["can_decline"]) == (
        True,
        True,
        False,
    )
    waiting = body(coordinator.client.get(f"{API}/agent-actions"))["items"]
    assert [item["id"] for item in waiting] == [action]
    with agent.client:
        seen = call(agent, "get_prepared_action", {"action_id": action})["structuredContent"]
    assert (seen["status"], seen["stalled"]) == ("running", True)
    again = coordinator.client.post(confirm, headers=csrf(coordinator.me))
    assert again.status_code == 200, again.text
    assert (body(again)["status"], body(again)["result_status"], body(again)["attempts"]) == (
        "completed",
        200,
        2,
    )
    assert len(body(coordinator.client.get(decisions))["items"]) == 1
    assert len(audits(database, "proposal.decided")) == 1
    assert [row.details["attempt"] for row in audits(database, "agent.action_confirmed")] == [
        1,
        2,
    ]
    [finished] = audits(database, "agent.action_finished")
    assert finished.details["result_status"] == 200
    assert finished.details["attempt"] == 2
    assert body(coordinator.client.get(f"{API}/agent-actions"))["items"] == []


def test_an_interrupted_run_whose_connection_ended_says_so(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    coordinator, _, action, decisions = _confirmed_then_interrupted(
        app_factory, monkeypatch, "Interrupted, then disconnected"
    )
    revoked = coordinator.client.delete(
        f"{API}/agent-connections/{connection_id(database, people['coordinator'])}",
        headers=csrf(coordinator.me),
    )
    assert revoked.status_code == 204
    # Within the run lease it is still running; revoking doesn't rewrite a confirmed run.
    assert body(coordinator.client.get(f"{API}/agent-actions/{action}"))["status"] == "running"
    _lease_passes(database, action)
    ended = body(coordinator.client.get(f"{API}/agent-actions/{action}"))
    assert (ended["status"], ended["can_confirm"], ended["can_decline"]) == (
        "interrupted",
        False,
        False,
    )
    refused = coordinator.client.post(
        f"{API}/agent-actions/{action}/confirm", headers=csrf(coordinator.me)
    )
    assert refused.status_code == 409
    assert refused.json()["error"]["code"] == "agent_action_decided"
    assert len(body(coordinator.client.get(decisions))["items"]) == 1
    assert body(coordinator.client.get(f"{API}/agent-actions"))["items"] == []


def test_declined_expired_and_cancelled_actions_never_run(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    proposals = [submitted_proposal(researcher, f"Waiting proposal {n}") for n in range(4)]
    coordinator = signed_in(app_factory, "coordinator", "department_coordinator")
    agent = connect(app_factory, coordinator)
    actions: list[str] = []
    with agent.client:
        for proposal in proposals:
            prepared = call(
                agent,
                "decide_proposal",
                {"version_id": proposal["current_revision"]["id"], "body": {"decision": "approve"}},
            )
            actions.append(prepared["structuredContent"]["action_id"])
        cancelled = call(agent, "cancel_prepared_action", {"action_id": actions[1]})
        assert cancelled["structuredContent"]["status"] == "cancelled"

    declined = coordinator.client.post(
        f"{API}/agent-actions/{actions[0]}/decline", headers=csrf(coordinator.me)
    )
    assert body(declined)["status"] == "declined"
    with database.begin() as connection:
        connection.execute(
            text(
                "UPDATE agent_actions SET expires_at = now() - interval '1 minute' WHERE id = :id"
            ),
            {"id": actions[2]},
        )
    assert body(coordinator.client.get(f"{API}/agent-actions/{actions[2]}"))["status"] == "expired"
    revoked = coordinator.client.delete(
        f"{API}/agent-connections/{connection_id(database, people['coordinator'])}",
        headers=csrf(coordinator.me),
    )
    assert revoked.status_code == 204
    assert (
        body(coordinator.client.get(f"{API}/agent-actions/{actions[3]}"))["status"] == "cancelled"
    )
    assert body(coordinator.client.get(f"{API}/agent-actions"))["items"] == []

    for action in actions:
        refused = coordinator.client.post(
            f"{API}/agent-actions/{action}/confirm", headers=csrf(coordinator.me)
        )
        assert refused.status_code == 409
    for proposal in proposals:
        decisions = coordinator.client.get(f"{API}/proposals/{proposal['id']}/decisions")
        assert body(decisions)["items"] == []
    assert audits(database, "proposal.decided") == []


def test_a_researchers_own_step_runs_but_a_staff_step_is_prepared(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    work = approved_work(app_factory)
    researcher = signed_in(app_factory, "researcher", "researcher")
    agent = connect(app_factory, researcher)
    with agent.client:
        step = call(
            agent,
            "take_workflow_step",
            {
                "research_work_id": work,
                "body": {"action": "START_DRAFT_SUBMISSION", "workflow_revision": 0},
            },
        )
    assert step["isError"] is False, step
    assert body(researcher.workflow(work))["revision"] == 1

    coordinator = signed_in(app_factory, "coordinator", "department_coordinator")
    staff = connect(app_factory, coordinator)
    with staff.client:
        assert tools(staff)["take_workflow_step"]["description"].endswith(
            "The result gives the link to send them."
        )
        prepared = call(
            staff,
            "take_workflow_step",
            {"research_work_id": work, "body": {"action": "ANY_STEP", "workflow_revision": 1}},
        )
    assert prepared["structuredContent"]["status"] == "pending"
    assert body(researcher.workflow(work))["revision"] == 1


# --- Boundaries of the agent's identity -----------------------------------------------------


def test_a_read_only_connection_cannot_write(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    agent = connect(app_factory, researcher, allow_write=False)
    assert agent.scope == "researchmap.read"
    with agent.client:
        listed = tools(agent)
        assert {"search_research", "get_prepared_action"} <= listed.keys()
        assert not {"create_proposal", "decide_proposal", "cancel_prepared_action"} & listed.keys()
        refused = call(agent, "create_proposal", {"body": {}})
    assert refused["isError"] is True
    assert payload(refused)["error"]["code"] == "tool_not_available"
    [recorded] = audits(database, "agent.tool_called")
    assert (recorded.details["tool"], recorded.details["status"]) == ("create_proposal", 403)
    # The identity itself refuses writes too, however the request is made.
    direct = forged(
        agent.client,
        AgentRequest(
            connection_id=connection_id(database, people["researcher"]),
            method="POST",
            path=f"{API}/proposals",
        ),
        {},
    )
    assert direct.status == 403
    assert direct.json()["error"]["code"] == "agent_read_only"


def test_agents_never_sign_out_switch_role_consent_or_confirm(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    agent = connect(app_factory, researcher)
    connection = connection_id(database, people["researcher"])
    supervisor = role_assignment(researcher.me, "supervisor")
    attempts: list[tuple[str, str, dict[str, Any] | None]] = [
        ("POST", f"{API}/auth/sign-out", None),
        ("POST", f"{API}/auth/password", {"current_password": "x", "new_password": "y" * 12}),
        ("PUT", f"{API}/me/active-role", {"assignment_id": supervisor}),
        ("POST", f"{API}/agent-authorizations/lookup", {"token": "rmq_" + "x" * 20}),
        ("GET", f"{API}/agent-connections", None),
        ("DELETE", f"{API}/agent-connections/{connection}", None),
        ("GET", f"{API}/agent-actions", None),
        ("POST", f"{API}/agent-actions/{uuid4()}/confirm", None),
    ]
    for method, path, json_body in attempts:
        refused = forged(
            agent.client,
            AgentRequest(connection_id=connection, method=method, path=path, writes_allowed=True),
            json_body,
        )
        assert refused.status == 403, (method, path, refused.body)
        assert refused.json()["error"]["code"] == "agent_not_allowed"
    with agent.client:
        listed = tools(agent)
    never = {"sign_in", "sign_out", "change_password", "switch_active_role", "approve_agent"}
    assert not {name for name in listed if name.startswith(tuple(never))}
    assert not {name for name in listed if "agent_connection" in name}


def test_an_agent_identity_is_good_only_for_the_request_it_was_made_for(
    database: Engine, people: dict[str, UUID]
) -> None:
    request = AgentRequest(connection_id=uuid4(), method="GET", path=f"{API}/me")
    for method, path, planted in (
        ("DELETE", f"{API}/me", request),
        ("GET", f"{API}/admin/users", request),
        ("GET", f"{API}/me", {"connection_id": str(uuid4()), "method": "GET"}),
    ):
        scope: dict[str, Any] = {
            "type": "http",
            "method": method,
            "scheme": "http",
            "server": ("researchmap.internal", 80),
            "path": path,
            "query_string": b"",
            "headers": [],
            AGENT_REQUEST_SCOPE_KEY: planted,
        }
        with pytest.raises(ApplicationProblem) as refused:
            authenticated_principal(Request(scope), database)
        assert refused.value.code == "agent_request_refused", (method, path)


# --- Revocation, tokens and secrets ---------------------------------------------------------


def test_revoking_a_connection_stops_the_agent_at_once(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    agent = connect(app_factory, researcher)
    with agent.client:
        assert mcp(agent, "tools/list").status_code == 200
        listed = body(researcher.client.get(f"{API}/agent-connections"))["items"]
        assert [
            (item["client_name"], item["role_code"], item["can_write"], item["status"])
            for item in listed
        ] == [("Test agent", "researcher", True, "active")]
        revoked = researcher.client.delete(
            f"{API}/agent-connections/{listed[0]['id']}", headers=csrf(researcher.me)
        )
        assert revoked.status_code == 204
        assert mcp(agent, "tools/list").status_code == 401
        renewed = agent.client.post(
            "/api/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": agent.refresh_token,
                "client_id": agent.client_id,
            },
        )
        assert renewed.status_code == 400
    assert body(researcher.client.get(f"{API}/agent-connections"))["items"] == []
    [revocation] = audits(database, "agent.connection_revoked")
    assert revocation.details == {"reason": "revoked_by_user"}
    assert revocation.actor_user_id == people["researcher"]


def test_tokens_are_hashed_rotated_expiring_and_never_logged(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    researcher = signed_in(app_factory, "researcher", "researcher")
    agent = connect(app_factory, researcher)
    with agent.client:
        call(agent, "get_me")
        renewed = agent.client.post(
            "/api/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": agent.refresh_token,
                "client_id": agent.client_id,
            },
        )
        assert renewed.status_code == 200, renewed.text
        fresh = body(renewed)
        assert fresh["refresh_token"] != agent.refresh_token
        assert fresh["expires_in"] == 3600
        rotated = Agent(
            agent.client, agent.client_id, fresh["access_token"], fresh["refresh_token"], ""
        )
        assert mcp(rotated, "tools/list").status_code == 200

        with database.connect() as connection:
            stored = " ".join(
                str(row)
                for table in (
                    "agent_tokens",
                    "agent_authorization_codes",
                    "agent_authorization_requests",
                    "agent_connections",
                    "agent_clients",
                    "audit_records",
                )
                for row in connection.execute(text(f"SELECT * FROM {table}"))
            )
            hashes = set(connection.execute(text("SELECT token_hash FROM agent_tokens")).scalars())
        assert hashlib.sha256(agent.access_token.encode()).hexdigest() in hashes
        for secret in (agent.access_token, agent.refresh_token, fresh["access_token"]):
            assert secret not in stored
            assert secret not in caplog.text

        # An access token stops at its expiry.
        with database.begin() as connection:
            connection.execute(
                text("UPDATE agent_tokens SET expires_at = now() WHERE kind = 'access'")
            )
        assert mcp(rotated, "tools/list").status_code == 401

        # A replaced refresh token presented again means it leaked: the connection ends.
        reused = agent.client.post(
            "/api/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": agent.refresh_token,
                "client_id": agent.client_id,
            },
        )
        assert reused.status_code == 400
        assert reused.json()["error"] == "invalid_grant"
        still = agent.client.post(
            "/api/oauth/token",
            data={
                "grant_type": "refresh_token",
                "refresh_token": fresh["refresh_token"],
                "client_id": agent.client_id,
            },
        )
        assert still.status_code == 400
    [revocation] = audits(database, "agent.connection_revoked")
    assert revocation.details == {"reason": "refresh_reuse"}


def test_codes_work_once_with_the_right_pkce_verifier(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    client = agent_client(app_factory)
    client_id = register(client)
    verifier, challenge = pkce()
    code = consent(researcher, authorize(client, client_id, challenge))
    wrong = exchange(client, client_id, code, pkce()[0])
    assert wrong.status_code == 400
    assert wrong.json()["error"] == "invalid_grant"
    first = exchange(client, client_id, code, verifier)
    assert first.status_code == 200, first.text
    replay = exchange(client, client_id, code, verifier)
    assert replay.status_code == 400
    # A used code presented again revokes what it created (RFC 6749, section 4.1.2).
    tokens = body(first)
    agent = Agent(client, client_id, tokens["access_token"], tokens["refresh_token"], "")
    with client:
        assert mcp(agent, "tools/list").status_code == 401
    [revocation] = audits(database, "agent.connection_revoked")
    assert revocation.details == {"reason": "code_replay"}


def test_clients_register_as_public_clients_for_this_server_only(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    client = agent_client(app_factory)
    plain = client.post(
        "/api/oauth/register",
        json={
            "client_name": "Remote over plain http",
            "redirect_uris": ["http://agent.example.org/callback"],
        },
    )
    assert plain.status_code == 400
    assert plain.json()["error"] == "invalid_redirect_uri"
    confidential = client.post(
        "/api/oauth/register",
        json={
            "client_name": "Asked for a secret",
            "redirect_uris": ["https://agent.example.org/callback"],
            "token_endpoint_auth_method": "client_secret_post",
        },
    )
    assert confidential.status_code == 201, confidential.text
    assert confidential.json()["token_endpoint_auth_method"] == "none"
    assert "client_secret" not in confidential.json()

    client_id = register(client)
    _, challenge = pkce()
    # Every authorization request must name this server's MCP endpoint (RFC 8707).
    for resource in ("https://other.example.org/mcp", None):
        request = {
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "http://localhost:9999/callback",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": "s",
        }
        if resource is not None:
            request["resource"] = resource
        refused = client.get("/api/oauth/authorize", params=request, follow_redirects=False)
        assert refused.status_code == 302, resource
        assert "error=invalid_target" in refused.headers["location"], resource

    resource = client.get("/.well-known/oauth-protected-resource/api/mcp").json()
    assert resource["resource"] == RESOURCE
    assert resource["authorization_servers"] == ["http://localhost/api/oauth"]
    server = client.get("/.well-known/oauth-authorization-server/api/oauth").json()
    assert server["issuer"] == "http://localhost/api/oauth"
    assert server["authorization_endpoint"] == "http://localhost/api/oauth/authorize"
    assert server["code_challenge_methods_supported"] == ["S256"]
    assert server["token_endpoint_auth_methods_supported"] == ["none"]
    unauthenticated = mcp(client, "tools/list")
    assert unauthenticated.status_code == 401
    assert "oauth-protected-resource/api/mcp" in unauthenticated.headers["www-authenticate"]


def test_consent_shows_the_request_and_only_the_user_answers_it(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    client = agent_client(app_factory)
    client_id = register(client, name="Claude Code")
    _, challenge = pkce()
    token = authorize(client, client_id, challenge)
    shown = researcher.client.post(
        f"{API}/agent-authorizations/lookup", json={"token": token}, headers=csrf(researcher.me)
    )
    assert shown.status_code == 200, shown.text
    assert body(shown)["client_name"] == "Claude Code"
    assert body(shown)["redirect_target"] == "http://localhost:9999"
    assert body(shown)["requested_write"] is True

    coordinator = signed_in(app_factory, "coordinator", "department_coordinator")
    someone_elses = researcher.client.post(
        f"{API}/agent-authorizations/approve",
        json={
            "token": token,
            "role_assignment_id": coordinator.me["active_role"]["assignment_id"],
        },
        headers=csrf(researcher.me),
    )
    assert someone_elses.status_code == 422
    assert someone_elses.json()["error"]["code"] == "invalid_role"

    anonymous = agent_client(app_factory).post(
        f"{API}/agent-authorizations/lookup", json={"token": token}
    )
    assert anonymous.status_code == 401
    denied = researcher.client.post(
        f"{API}/agent-authorizations/deny", json={"token": token}, headers=csrf(researcher.me)
    )
    assert "error=access_denied" in body(denied)["redirect_to"]
    gone = researcher.client.post(
        f"{API}/agent-authorizations/lookup", json={"token": token}, headers=csrf(researcher.me)
    )
    assert gone.status_code == 404
    assert gone.json()["error"]["code"] == "agent_authorization_not_found"


def test_deactivation_password_resets_and_ended_roles_cut_agents_off(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    with database.connect() as connection:
        cs = str(find_department_id(connection, science(database), "CS"))
    grants = [{"role_code": "researcher", "department_id": cs}]
    users = {
        "una": person(app_factory, "una", "Una", grants),
        "vic": person(app_factory, "vic", "Vic", grants),
        "wes": person(
            app_factory, "wes", "Wes", grants + [{"role_code": "supervisor", "department_id": cs}]
        ),
    }
    actors = {name: signed_in(app_factory, name, "researcher") for name in users}
    agents = {name: connect(app_factory, actor) for name, actor in actors.items()}
    admin = Actor(app_factory(), "admin")
    deactivated = admin.client.patch(
        f"{API}/admin/users/{users['una']}", json={"status": "inactive"}, headers=csrf(admin.me)
    )
    assert deactivated.status_code == 200, deactivated.text
    reset = admin.client.post(
        f"{API}/admin/users/{users['vic']}/password",
        json={"temporary_password": "temporary-password-9"},
        headers=csrf(admin.me),
    )
    assert reset.status_code == 204, reset.text
    ended = admin.client.delete(
        f"{API}/admin/users/{users['wes']}/role-assignments/"
        f"{role_assignment(actors['wes'].me, 'researcher')}",
        headers=csrf(admin.me),
    )
    assert ended.status_code == 204, ended.text
    for name, agent in agents.items():
        with agent.client:
            assert mcp(agent, "tools/list").status_code == 401, name
    reasons = sorted(row.details["reason"] for row in audits(database, "agent.connection_revoked"))
    assert reasons == ["account_deactivated", "password_reset"]
    wes = signed_in(app_factory, "wes", "supervisor")
    [listed] = body(wes.client.get(f"{API}/agent-connections"))["items"]
    assert listed["status"] == "role_ended"


def test_tool_calls_are_limited_per_connection(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    researcher = signed_in(app_factory, "researcher", "researcher")
    client = app_factory(
        agent_access=AgentAccessSettings(
            enabled=True, base_url="http://localhost", calls_per_minute=2
        )
    )
    client_id = register(client)
    verifier, challenge = pkce()
    code = consent(researcher, authorize(client, client_id, challenge))
    tokens = body(exchange(client, client_id, code, verifier))
    agent = Agent(client, client_id, tokens["access_token"], tokens["refresh_token"], "")
    with client:
        assert call(agent, "get_me")["isError"] is False
        assert call(agent, "get_me")["isError"] is False
        third = call(agent, "get_me")
    assert third["isError"] is True
    assert payload(third)["error"]["code"] == "rate_limited"
    # Calls over the limit aren't recorded, so a runaway agent can't flood the audit log.
    assert [row.details["status"] for row in audits(database, "agent.tool_called")] == [200, 200]


def test_files_go_in_and_out_as_base64(
    app_factory: AppFactory,
    database: Engine,
    people: dict[str, UUID],
    submission_store: SubmissionFileStore,
) -> None:
    work = approved_work(app_factory)
    relay_outbox(database, submission_outbox_handlers(), batch_size=200)
    researcher = signed_in(app_factory, "researcher", "researcher")
    moved(researcher, work, "START_DRAFT_SUBMISSION", 0)
    submission = open_submission(researcher, work)
    content = pdf_bytes("Uploaded by an agent")
    agent = connect(app_factory, researcher)
    with agent.client:
        sent = call(
            agent,
            "upload_submission_version",
            {
                "submission_id": submission,
                "file_name": "agent draft.pdf",
                "media_type": "application/pdf",
                "content_base64": base64.b64encode(content).decode(),
                "sha256": hashlib.sha256(content).hexdigest(),
            },
        )
        assert sent["isError"] is False, sent
        version = sent["structuredContent"]["id"]
        scan(database, submission_store)
        fetched = call(agent, "download_submission_file", {"version_id": version})
        assert fetched["isError"] is False, fetched
        assert fetched["content"][1]["resource"]["mimeType"] == "application/pdf"
        assert base64.b64decode(fetched["content"][1]["resource"]["blob"]) == content
        broken = call(
            agent,
            "upload_submission_version",
            {"submission_id": submission, "file_name": "x.pdf", "content_base64": "not base64!"},
        )
    assert payload(broken)["error"]["code"] == "invalid_arguments"
    statuses = [row.details["status"] for row in audits(database, "agent.tool_called")]
    assert statuses == [201, 200, 422]


def test_agent_access_is_off_unless_turned_on(
    app_factory: AppFactory, database: Engine, people: dict[str, UUID]
) -> None:
    client = app_factory()
    assert client.post("/api/mcp", json={}).status_code == 404
    assert client.get("/.well-known/oauth-protected-resource/api/mcp").status_code == 404
    assert client.get("/api/oauth/authorize").status_code == 404
    researcher = Actor(client, "researcher")
    off = researcher.client.get(f"{API}/agent-connections")
    assert off.status_code == 404
    assert off.json()["error"]["code"] == "agent_access_disabled"
