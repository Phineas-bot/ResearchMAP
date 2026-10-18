"""The in-app user guide, one Markdown file shared by `/docs` and the help assistant (RM-118).

``guide/user-guide.md`` holds a title, a lead paragraph and sections headed
``## Title {#id}``. The API serves it to everyone, signed in or not, as the public
`/docs` page did before. Its version is a digest of the file, so anything derived from
the guide, such as a cached answer, can tell when the guide has changed.
"""

import hashlib
import re
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from fastapi import APIRouter, Response
from pydantic import BaseModel

GUIDE_PATH = Path(__file__).with_name("guide") / "user-guide.md"
_SECTION = re.compile(r"^## (?P<title>.+?) \{#(?P<id>[a-z0-9-]+)\}\s*$")

router = APIRouter()


class GuideError(ValueError):
    """The guide file does not follow the expected layout."""


@dataclass(frozen=True, slots=True)
class GuideSection:
    id: str
    title: str
    markdown: str


@dataclass(frozen=True, slots=True)
class Guide:
    version: str
    title: str
    lead: str
    sections: tuple[GuideSection, ...]


def parse_guide(text: str) -> Guide:
    # Line endings depend on the checkout, not the content: the version must not.
    text = text.replace("\r\n", "\n")
    lines = text.split("\n")
    if not lines or not lines[0].startswith("# "):
        raise GuideError("the guide must start with '# <title>'")
    title = lines[0][2:].strip()
    lead_lines: list[str] = []
    sections: list[GuideSection] = []
    current: tuple[str, str] | None = None
    body: list[str] = []

    def close() -> None:
        if current is not None:
            sections.append(GuideSection(current[0], current[1], "\n".join(body).strip()))

    for line in lines[1:]:
        if line.startswith("## "):
            match = _SECTION.match(line)
            if match is None:
                raise GuideError(f"section heading without an id: {line!r}")
            close()
            current, body = (match["id"], match["title"].strip()), []
        elif current is None:
            lead_lines.append(line)
        else:
            body.append(line)
    close()
    ids = [section.id for section in sections]
    if len(ids) != len(set(ids)):
        raise GuideError("section ids must be unique")
    if not sections:
        raise GuideError("the guide has no sections")
    return Guide(
        version=hashlib.sha256(text.encode()).hexdigest()[:16],
        title=title,
        lead=" ".join(part.strip() for part in lead_lines if part.strip()),
        sections=tuple(sections),
    )


@cache
def user_guide() -> Guide:
    return parse_guide(GUIDE_PATH.read_text(encoding="utf-8"))


class GuideSectionView(BaseModel):
    id: str
    title: str
    # A small Markdown subset: paragraphs, numbered and bulleted lists, "> " callouts,
    # **bold**, *italic* and `code`. ``{mcp_endpoint}`` stands for this site's MCP address.
    markdown: str


class GuideView(BaseModel):
    version: str
    title: str
    lead: str
    sections: list[GuideSectionView]


@router.get("/guide", response_model=GuideView)
def guide_route(response: Response) -> GuideView:
    """The user guide, for everyone."""
    guide = user_guide()
    response.headers["Cache-Control"] = "public, max-age=300"
    return GuideView(
        version=guide.version,
        title=guide.title,
        lead=guide.lead,
        sections=[
            GuideSectionView(id=section.id, title=section.title, markdown=section.markdown)
            for section in guide.sections
        ],
    )
