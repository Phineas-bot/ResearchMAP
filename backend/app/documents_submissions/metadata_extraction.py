"""Deterministic metadata candidates from processed text (RM-033), as approved on issue #25.

The extractor reads a COMPLETE run's normalized text and proposes a title, an abstract
and keywords. It uses fixed rules and no AI, so the same text always yields the same
candidates. Each result is either ``FOUND``, with the exact span it came from, or
``NOT_FOUND``. Confidence is a label, never a score:

- ``LABELED``: found under an explicit heading or label, such as "Abstract" or
  "Keywords:".
- ``POSITIONAL``: inferred from where it sits, such as a title taken from the first line.
- ``NOT_APPLICABLE``: nothing was found.

Spans follow RM-032: for a PDF, the page number and offsets within that page's
normalized text; for a DOCX, offsets within the document's normalized text.
"""

import re
from dataclasses import dataclass
from typing import Literal

EXTRACTOR_NAME = "heuristic-metadata"
EXTRACTOR_VERSION = "1"
PAGE_SEPARATOR = "\n\f\n"
TITLE_MAX = 300
ABSTRACT_MAX = 5000
KEYWORDS_MAX = 20
KEYWORD_MAX = 100
# The DOCX lines searched for a title; a PDF title comes from its first page.
TITLE_SEARCH_LINES = 40

Field = Literal["TITLE", "ABSTRACT", "KEYWORDS"]
Outcome = Literal["FOUND", "NOT_FOUND"]
Confidence = Literal["LABELED", "POSITIONAL", "NOT_APPLICABLE"]

_HEADINGS = frozenset(
    {
        "abstract",
        "summary",
        "introduction",
        "background",
        "literature review",
        "methodology",
        "methods",
        "results",
        "discussion",
        "conclusion",
        "conclusions",
        "recommendations",
        "acknowledgements",
        "acknowledgments",
        "table of contents",
        "contents",
        "references",
        "bibliography",
    }
)
_TITLE_LABEL = re.compile(r"^title\s*[:：]\s*(\S.*)$", re.IGNORECASE)
_ABSTRACT_LABEL = re.compile(r"^abstract\s*(?:[:.\-–—]\s*(.*))?$", re.IGNORECASE)
_KEYWORDS_LABEL = re.compile(
    r"^(?:keywords|key words|index terms)\s*[:：\-–—]\s*(\S.*)$", re.IGNORECASE
)
_KEYWORD_SEPARATORS = re.compile(r"[;,·•]")
_WHITESPACE = re.compile(r"\s+")
_LETTER = re.compile(r"[^\W\d_]")


@dataclass(frozen=True, slots=True)
class FieldResult:
    field: Field
    outcome: Outcome
    confidence: Confidence
    # Exactly the text of the span, for FOUND results.
    value: str | None = None
    # Keywords only: the extracted list, normalized.
    keywords: tuple[str, ...] | None = None
    page_number: int | None = None
    start_offset: int | None = None
    end_offset: int | None = None


@dataclass(frozen=True, slots=True)
class _Line:
    text: str
    start: int
    end: int

    @property
    def label(self) -> str:
        return self.text.strip().rstrip(":").strip().casefold()


def _lines(text: str) -> list[_Line]:
    found: list[_Line] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        found.append(_Line(line, offset, offset + len(line)))
        offset += len(raw)
    return found


def _stripped_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    """The span without surrounding whitespace, or None when nothing is left."""
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return (start, end) if end > start else None


def _is_boundary(line: _Line) -> bool:
    return line.label in _HEADINGS or bool(_KEYWORDS_LABEL.match(line.text.strip()))


def pages_of(normalized_text: str, page_count: int) -> list[tuple[int | None, str]]:
    """The run's text by page: numbered pages for a PDF, one unnumbered text for a DOCX."""
    if page_count <= 0:
        return [(None, normalized_text)]
    pages = normalized_text.split(PAGE_SEPARATOR)
    if len(pages) != page_count:
        # A page whose own text held the separator: search the text as one unit instead
        # of guessing where the pages meet.
        return [(None, normalized_text)]
    return [(number, text) for number, text in enumerate(pages, start=1)]


def normalize_keywords(values: list[str]) -> tuple[str, ...]:
    """Trim, collapse whitespace and drop case-insensitive repeats, keeping the first form."""
    seen: set[str] = set()
    kept: list[str] = []
    for value in values:
        keyword = _WHITESPACE.sub(" ", value).strip().strip(".").strip()
        folded = keyword.casefold()
        if keyword and folded not in seen:
            seen.add(folded)
            kept.append(keyword)
    return tuple(kept)


def _found(
    field: Field,
    confidence: Confidence,
    page: int | None,
    text: str,
    span: tuple[int, int],
    keywords: tuple[str, ...] | None = None,
) -> FieldResult:
    start, end = span
    return FieldResult(
        field=field,
        outcome="FOUND",
        confidence=confidence,
        value=text[start:end],
        keywords=keywords,
        page_number=page,
        start_offset=start,
        end_offset=end,
    )


def _title(pages: list[tuple[int | None, str]]) -> FieldResult:
    page, text = pages[0]
    lines = _lines(text)
    if page is None:
        lines = lines[:TITLE_SEARCH_LINES]
    for line in lines:
        labelled = _TITLE_LABEL.match(line.text.strip())
        if labelled:
            offset = line.start + line.text.index(labelled.group(1))
            span = _stripped_span(text, offset, line.end)
            if span and span[1] - span[0] <= TITLE_MAX:
                return _found("TITLE", "LABELED", page, text, span)
    for line in lines:
        stripped = line.text.strip()
        if (
            3 <= len(stripped) <= TITLE_MAX
            and _LETTER.search(stripped)
            and not _is_boundary(line)
            and not _ABSTRACT_LABEL.match(stripped)
        ):
            span = _stripped_span(text, line.start, line.end)
            if span:
                return _found("TITLE", "POSITIONAL", page, text, span)
    return FieldResult("TITLE", "NOT_FOUND", "NOT_APPLICABLE")


def _abstract(pages: list[tuple[int | None, str]]) -> FieldResult:
    for page, text in pages:
        lines = _lines(text)
        for index, line in enumerate(lines):
            labelled = _ABSTRACT_LABEL.match(line.text.strip())
            if not labelled:
                continue
            rest = labelled.group(1)
            if rest:
                start = line.start + line.text.index(rest)
                body = lines[index + 1 :]
                end = line.end
            else:
                start = lines[index + 1].start if index + 1 < len(lines) else line.end
                body = lines[index + 1 :]
                end = start
            for following in body:
                if _is_boundary(following):
                    break
                end = following.end
                if end - start >= ABSTRACT_MAX:
                    end = start + ABSTRACT_MAX
                    break
            span = _stripped_span(text, start, end)
            if span:
                return _found("ABSTRACT", "LABELED", page, text, span)
    return FieldResult("ABSTRACT", "NOT_FOUND", "NOT_APPLICABLE")


def _keywords(pages: list[tuple[int | None, str]]) -> FieldResult:
    for page, text in pages:
        for line in _lines(text):
            labelled = _KEYWORDS_LABEL.match(line.text.strip())
            if not labelled:
                continue
            offset = line.start + line.text.index(labelled.group(1))
            span = _stripped_span(text, offset, line.end)
            if span is None:
                continue
            keywords = tuple(
                keyword
                for keyword in normalize_keywords(
                    _KEYWORD_SEPARATORS.split(text[span[0] : span[1]])
                )
                if len(keyword) <= KEYWORD_MAX
            )[:KEYWORDS_MAX]
            if keywords:
                return _found("KEYWORDS", "LABELED", page, text, span, keywords)
    return FieldResult("KEYWORDS", "NOT_FOUND", "NOT_APPLICABLE")


def extract_metadata(normalized_text: str, page_count: int) -> tuple[FieldResult, ...]:
    """One result per field, in field order."""
    pages = pages_of(normalized_text, page_count)
    return (_title(pages), _abstract(pages), _keywords(pages))
