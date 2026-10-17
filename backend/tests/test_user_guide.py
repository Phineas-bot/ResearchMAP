"""The user guide shared by /docs and the help assistant (RM-118)."""

import pytest
from fastapi.testclient import TestClient

from app.main import create_app
from app.system.user_guide import GuideError, parse_guide, user_guide

ROLE_SECTIONS = {
    "propose",
    "submit",
    "supervisors",
    "coordinators",
    "deans",
    "research-administrators",
    "system-administrators",
}


def test_every_role_has_a_section_and_ids_are_stable() -> None:
    guide = user_guide()
    ids = [section.id for section in guide.sections]
    assert set(ids) >= ROLE_SECTIONS
    # Links into /docs#… depend on these ids.
    assert ids[:4] == ["search", "sign-in", "propose", "submit"]
    assert "agents" in ids and "evidence" in ids
    assert all(section.markdown for section in guide.sections)
    assert len(guide.version) == 16


def test_anyone_can_read_the_guide() -> None:
    with TestClient(create_app()) as client:
        reply = client.get("/api/v1/guide")
    assert reply.status_code == 200
    body = reply.json()
    assert body["title"] == "Using ResearchMAP"
    assert body["version"] == user_guide().version
    assert [section["id"] for section in body["sections"]] == [
        section.id for section in user_guide().sections
    ]
    assert "public" in reply.headers["cache-control"]


def test_the_layout_is_checked() -> None:
    guide = parse_guide("# Title\n\nLead text\nmore lead.\n\n## One {#one}\n\nBody.\n")
    assert guide.lead == "Lead text more lead."
    assert guide.sections[0].markdown == "Body."
    with pytest.raises(GuideError):
        parse_guide("No title\n## One {#one}\n")
    with pytest.raises(GuideError):
        parse_guide("# Title\n## Heading without id\n")
    with pytest.raises(GuideError):
        parse_guide("# Title\n## One {#same}\nA\n## Two {#same}\nB\n")
    assert parse_guide("# T\n## A {#a}\nx\n").version != parse_guide("# T\n## A {#a}\ny\n").version
    # The same content gives the same version on any checkout's line endings.
    windows = "# T\r\n## A {#a}\r\nx\r\n"
    assert parse_guide(windows).version == parse_guide(windows.replace("\r\n", "\n")).version
