# pyright: reportUnknownParameterType=false

from uuid import UUID

import pytest
from api_support import API
from fastapi.testclient import TestClient

pytestmark = pytest.mark.postgres

ZERO_ID = "00000000-0000-0000-0000-000000000000"
PROTECTED_ACTIONS = [
    ("proposal.author", "POST", "/proposals"),
    ("research_work.participate", "GET", f"/research-works/{ZERO_ID}/workflow"),
    ("research_work.supervise", "POST", f"/research-works/{ZERO_ID}/transitions"),
    ("submission.review", "GET", "/submission-reviews"),
    ("proposal.department_decide", "POST", f"/proposal-versions/{ZERO_ID}/reviews"),
    ("team.department_manage", "POST", f"/research-works/{ZERO_ID}/assignments"),
    ("standard.faculty_manage", "POST", "/standard-profiles"),
    ("publication.faculty_decide", "POST", f"/publication-requests/{ZERO_ID}/decisions"),
    ("coverage.governance_read", "GET", "/analytics/coverage?dimension=department"),
    ("historical_import.stage", "POST", "/import-batches"),
    ("historical_import.commit", "POST", f"/import-batches/{ZERO_ID}/commit"),
    ("user_profile.scoped_read", "GET", f"/users/{ZERO_ID}"),
    ("identity.administer", "GET", "/admin/users"),
    ("organization.administer", "POST", "/admin/faculties"),
    ("taxonomy.curate", "GET", "/admin/taxonomy/research-areas"),
    ("audit.governance_search", "GET", "/audit-records"),
    ("notification.own_read", "GET", "/notifications"),
    ("research_search.scoped_query", "GET", "/research-search?q=research"),
    ("classification.propose", "POST", f"/research-works/{ZERO_ID}/classifications"),
    (
        "classification.decide",
        "POST",
        f"/research-works/{ZERO_ID}/classifications/research-areas/{ZERO_ID}/decision",
    ),
    ("submission_file.download", "GET", f"/submission-versions/{ZERO_ID}/file"),
    ("agent.connect", "POST", "/agent-authorizations/approve"),
    ("agent.manage", "GET", "/agent-connections"),
]


@pytest.mark.parametrize(("action", "method", "path"), PROTECTED_ACTIONS, ids=lambda value: value)
def test_release_matrix_protected_actions_require_authentication(
    client: TestClient,
    people: dict[str, UUID],
    action: str,
    method: str,
    path: str,
) -> None:
    assert people and action

    response = client.request(method, f"{API}{path}", json={})

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "authentication_required"
