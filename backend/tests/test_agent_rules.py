"""Agent access rules that need no database (RM-098, ADR-016)."""

import base64
import json
from collections import Counter
from collections.abc import Iterator
from uuid import uuid4

import pytest
from fastapi import FastAPI
from jsonschema import Draft202012Validator

from app.agents.catalogue import NEVER, OPERATIONS, Kind, classified
from app.agents.server import RateLimiter
from app.agents.settings import AgentAccessSettings
from app.agents.tools import (
    ToolDefinition,
    ToolInputError,
    build_tools,
    prepare_request,
    route_capabilities,
    without_secrets,
)
from app.identity.public import AgentAccessError, check_redirect_uri, role_capabilities
from app.main import create_app
from app.system.readiness import ReadinessService
from app.system.settings import ConfigurationError

API = "/api/v1"
# Decisions an agent may only prepare: academic, publication, team and account decisions
# (the owner's decision of 2026-10-06, ADR-016).
DECISIONS = {
    ("POST", "/proposal-versions/{version_id}/reviews"),
    ("POST", "/submission-reviews/{case_id}/decisions"),
    ("POST", "/publication-requests/{request_id}/decisions"),
    ("POST", "/publication-records/{record_id}/withdrawals"),
    ("POST", "/research-works/{research_work_id}/classifications/{kind}/{entry_id}/decision"),
    ("POST", "/metadata-candidates/{candidate_id}/decisions"),
    ("POST", "/research-works/{research_work_id}/assignments"),
    ("POST", "/research-works/{research_work_id}/assignments/{assignment_id}/end"),
    ("POST", "/research-works/{research_work_id}/participants"),
    ("POST", "/research-works/{research_work_id}/participants/{participant_id}/end"),
    ("POST", "/research-works/{research_work_id}/recognitions"),
    ("POST", "/recognitions/{recognition_id}/revoke"),
    ("POST", "/import-batches/{batch_id}/decisions"),
    ("POST", "/import-batches/{batch_id}/commit"),
}


@pytest.fixture(scope="module")
def app() -> Iterator[FastAPI]:
    yield create_app(
        readiness_service=ReadinessService(checkers=[]),
        agent_access=AgentAccessSettings(enabled=True, base_url="http://localhost"),
    )


@pytest.fixture(scope="module")
def tools(app: FastAPI) -> dict[str, ToolDefinition]:
    return build_tools(app)


def test_every_api_operation_is_classified_exactly_once(app: FastAPI) -> None:
    served = set(route_capabilities(app))
    kinds = classified()
    assert served - kinds.keys() == set(), "classify these in app/agents/catalogue.py"
    assert kinds.keys() - served == set(), "these catalogue entries match no API operation"
    names = Counter(operation.name for operation in OPERATIONS)
    assert [name for name, count in names.items() if count > 1] == []
    pairs = Counter((operation.method, operation.path) for operation in OPERATIONS)
    assert [pair for pair, count in pairs.items() if count > 1] == []
    assert not NEVER & set(pairs)


def test_reads_change_nothing_and_every_read_is_a_tool() -> None:
    for (method, path), kind in classified().items():
        if kind is Kind.READ:
            assert method == "GET", path
        if method == "GET":
            assert kind in {Kind.READ, Kind.NEVER}, path


def test_every_decision_is_only_prepared() -> None:
    kinds = classified()
    for method, path in DECISIONS:
        assert kinds[(method, API + path)] is Kind.CONFIRM, path
    # Every account and role change is a decision too.
    for (method, path), kind in kinds.items():
        if path.startswith(API + "/admin/users") and method != "GET":
            assert kind is Kind.CONFIRM, path
    assert kinds[("POST", API + "/research-works/{research_work_id}/transitions")] is (
        Kind.WORKFLOW
    )


def test_agents_never_reach_sessions_credentials_or_agent_access() -> None:
    for (_, path), kind in classified().items():
        if path.startswith((API + "/auth/", API + "/agent-")):
            assert kind is Kind.NEVER, path
    assert classified()[("PUT", API + "/me/active-role")] is Kind.NEVER


def test_tools_take_the_apis_own_schemas(tools: dict[str, ToolDefinition]) -> None:
    assert len(tools) == len(OPERATIONS)
    for name, tool in tools.items():
        schema = tool.input_schema
        Draft202012Validator.check_schema(schema)
        assert schema["additionalProperties"] is False, name
        assert set(tool.path_params) <= set(schema["required"]), name
        assert ("idempotency_key" in schema["properties"]) is (tool.operation.kind is not Kind.READ)
        if tool.operation.upload:
            assert {"file_name", "content_base64"} <= set(schema["required"]), name
            assert "body" not in schema["properties"], name
    assert {name for name, tool in tools.items() if tool.operation.upload} == {
        "upload_submission_version",
        "upload_import_record_file",
    }


def test_tools_follow_the_roles_capabilities(tools: dict[str, ToolDefinition]) -> None:
    def usable(role_code: str, *, can_write: bool = True) -> set[str]:
        capabilities = role_capabilities(role_code)
        return {
            name
            for name, tool in tools.items()
            if tool.available_to(capabilities, can_write=can_write)
        }

    # A tool is hidden only when its route requires a capability the role lacks; other
    # routes decide in the service, and the tool answers exactly as the API does.
    researcher = usable("researcher")
    assert {"create_proposal", "upload_submission_version", "search_research"} <= researcher
    assert not {"list_users", "create_user", "grant_role"} & researcher
    administrator = usable("system_administrator")
    assert {"list_users", "create_user", "grant_role"} <= administrator
    assert "create_proposal" not in administrator
    reading = usable("researcher", can_write=False)
    assert reading == {name for name in researcher if tools[name].operation.kind is Kind.READ}
    assert role_capabilities("no_such_role") == frozenset()


def test_tool_arguments_become_the_exact_api_request(tools: dict[str, ToolDefinition]) -> None:
    prepared = prepare_request(
        tools["get_user_profile"],
        {"user_id": "00000000-0000-0000-0000-000000000001"},
        max_file_bytes=1024,
    )
    assert (prepared.method, prepared.path) == (
        "GET",
        API + "/users/00000000-0000-0000-0000-000000000001",
    )
    assert prepared.idempotency_key is None
    assert "idempotency-key" not in prepared.headers

    draft = {
        "title": "x",
        "research_type": "BSC_PROJECT",
        "semester_id": "00000000-0000-0000-0000-000000000003",
    }
    created = prepare_request(
        tools["create_proposal"],
        {"body": draft, "idempotency_key": "agent-retry-1"},
        max_file_bytes=1024,
    )
    assert json.loads(created.body) == draft
    assert created.headers["content-type"] == "application/json"
    assert created.headers["idempotency-key"] == "agent-retry-1"
    generated = prepare_request(tools["create_proposal"], {"body": draft}, max_file_bytes=1024)
    assert generated.idempotency_key is not None
    assert generated.idempotency_key.startswith("agent-")

    upload = prepare_request(
        tools["upload_submission_version"],
        {
            "submission_id": "00000000-0000-0000-0000-000000000002",
            "file_name": 'report".pdf',
            "media_type": "application/pdf",
            "content_base64": base64.b64encode(b"%PDF-1.7").decode(),
        },
        max_file_bytes=1024,
    )
    assert upload.headers["content-type"].startswith("multipart/form-data; boundary=")
    assert b'filename="report.pdf"' in upload.body
    assert b"%PDF-1.7" in upload.body


@pytest.mark.parametrize(
    ("tool", "arguments", "message"),
    [
        ("create_proposal", {"body": {}}, "'title' is a required property"),
        ("get_user_profile", {"user_id": "u", "unknown": 1}, "Additional properties"),
        ("get_user_profile", {}, "'user_id' is a required property"),
        (
            "upload_submission_version",
            {"submission_id": "s", "file_name": "a.pdf", "content_base64": "%%%"},
            "valid base64",
        ),
        (
            "upload_submission_version",
            {
                "submission_id": "s",
                "file_name": "a.pdf",
                "content_base64": base64.b64encode(b"x" * 2048).decode(),
            },
            "larger than",
        ),
    ],
)
def test_arguments_the_api_would_refuse_never_become_a_request(
    tools: dict[str, ToolDefinition], tool: str, arguments: dict[str, object], message: str
) -> None:
    with pytest.raises(ToolInputError, match=message):
        prepare_request(tools[tool], arguments, max_file_bytes=1024)


def test_secrets_are_hidden_from_agents() -> None:
    assert without_secrets(
        {"csrf_token": "c", "user": {"email": "e"}, "items": [{"temporary_password": "t"}]}
    ) == {
        "csrf_token": "[hidden]",
        "user": {"email": "e"},
        "items": [{"temporary_password": "[hidden]"}],
    }


@pytest.mark.parametrize(
    "uri",
    [
        "https://agent.example.org/callback",
        "http://localhost:33418/callback",
        "http://127.0.0.1/callback",
        "http://[::1]:8080/callback",
        "com.example.agent:/oauth/callback",
    ],
)
def test_redirects_go_to_https_this_computer_or_an_app(uri: str) -> None:
    check_redirect_uri(uri)


@pytest.mark.parametrize(
    "uri",
    [
        "http://agent.example.org/callback",
        "https:///callback",
        "https://agent.example.org/callback#fragment",
        "javascript:alert(1)",
        "data:text/html,hi",
        "file:///etc/passwd",
        "/relative/callback",
    ],
)
def test_other_redirects_are_refused(uri: str) -> None:
    with pytest.raises(AgentAccessError) as refused:
        check_redirect_uri(uri)
    assert refused.value.code == "invalid_redirect_uri"


def test_agent_access_is_off_by_default_and_checked_when_on() -> None:
    assert AgentAccessSettings.from_environment({}).enabled is False
    on = AgentAccessSettings.from_environment(
        {"AGENT_ACCESS_ENABLED": "true", "PUBLIC_BASE_URL": "https://research.ictu.example/"}
    )
    assert on.enabled
    assert on.issuer_url == "https://research.ictu.example/api/oauth"
    assert on.resource_url == "https://research.ictu.example/api/mcp"
    assert on.consent_url == "https://research.ictu.example/connect-agent"
    assert on.calls_per_minute == 60
    local = AgentAccessSettings.from_environment(
        {"AGENT_ACCESS_ENABLED": "1", "PUBLIC_BASE_URL": "http://localhost:3000"}
    )
    assert local.resource_url == "http://localhost:3000/api/mcp"
    for values, message in (
        ({"AGENT_ACCESS_ENABLED": "true"}, "needs PUBLIC_BASE_URL"),
        (
            {"AGENT_ACCESS_ENABLED": "true", "PUBLIC_BASE_URL": "http://research.example"},
            "https outside",
        ),
        (
            {"AGENT_ACCESS_ENABLED": "true", "PUBLIC_BASE_URL": "https://research.example/app"},
            "without a path",
        ),
        ({"AGENT_TOOL_CALLS_PER_MINUTE": "0"}, "from 1 to 10000"),
        ({"AGENT_TOOL_CALLS_PER_MINUTE": "many"}, "from 1 to 10000"),
    ):
        with pytest.raises(ConfigurationError, match=message):
            AgentAccessSettings.from_environment(values)


def test_each_connection_gets_its_own_rolling_minute() -> None:
    now = [0.0]
    limiter = RateLimiter(2, clock=lambda: now[0])
    first, second = uuid4(), uuid4()
    assert limiter.allow(first)
    assert limiter.allow(first)
    assert not limiter.allow(first)
    assert limiter.allow(second)
    now[0] = 59.9
    assert not limiter.allow(first)
    now[0] = 60.0
    assert limiter.allow(first)
