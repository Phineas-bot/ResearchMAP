"""Reading a submission's extracted text for compliance rules (RM-107).

Everything here is deterministic and works on the normalized text that document
processing stored, where PDF pages are joined by ``PAGE_BREAK``. It is evidence for a
person to check, not a verdict: headings are recognised from whole lines, so a document
laid out unusually may need a reviewer's eye.

- **Tolerant headings.** A line matches a title when both normalize to the same words:
  letter case, chapter, section, part and appendix prefixes ("Chapter 2", "CHAPTER TWO",
  "Section 3.1"), leading numbering ("2.", "2.1", "II.", "a)"), punctuation and dashes
  are ignored. The whole line must match, so a sentence or a table-of-contents entry
  with a page number ("Literature Review ..... 12") is not a heading. A short label
  before a colon also counts, so "Keywords: energy, sensors" has a Keywords section.
- **Abstract.** From an "Abstract" heading (or a line starting "Abstract:") to the next
  heading-like line: a keywords line, a known front-matter or chapter heading, or a
  numbered heading.
- **Keywords.** A line starting "Keywords", "Key words" or "Index terms" followed by a
  colon or dash, or such a heading followed by the list; items are split on commas,
  semicolons and bullets.
- **Main text.** From the first "Introduction" or "Chapter 1" heading to the
  "References" or "Bibliography" heading, or to the end when there is none.
"""

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass

PAGE_BREAK = "\n\f\n"
HEADING_MAX_CHARACTERS = 150
# A label before a colon, such as "Keywords" in "Keywords: energy, sensors".
INLINE_LABEL_MAX_CHARACTERS = 40

_NUMBER_WORDS = (
    "one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen"
    "|fifteen|sixteen|seventeen|eighteen|nineteen|twenty"
)
_DASHES = re.compile(r"[‐-―−_]")
_PREFIX = re.compile(
    rf"^(?:chapter|chap\.?|section|part|appendix)\s+(?:\d+(?:\.\d+)*|[ivxlcdm]+|{_NUMBER_WORDS}|[a-z])\b[.:)]?\s*"
)
_NUMBERING = re.compile(r"^(?:\d+(?:\.\d+)*\.?|[ivxlcdm]+[.)]|[a-z][.)])\s+")
_NOT_WORD = re.compile(r"[^\w\s]")
_SPACES = re.compile(r"\s+")
_WORD = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*")
_KEYWORDS_LINE = re.compile(
    r"^\s*(?:key\s*words?|index\s+terms)\s*[:–—-]\s*(?P<items>.*)$", re.IGNORECASE
)
_ABSTRACT_INLINE = re.compile(r"^\s*abstract\s*[:.–—-]\s*(?P<text>\S.*)$", re.IGNORECASE)
_CHAPTER_LINE = re.compile(rf"^\s*chapter\s+(?:\d+|[ivxlcdm]+|{_NUMBER_WORDS})\b", re.IGNORECASE)
_FIRST_CHAPTER = re.compile(r"^\s*chapter\s+(?:1|one|i)\b", re.IGNORECASE)
_NUMBERED_HEADING = re.compile(r"^\s*\d+(?:\.\d+)*\.?\s+[A-Z]")
_ITEM_SEPARATORS = re.compile(r"[,;•·|]")
_DOT_LEADERS = re.compile(r"(?:\.\s*){4,}|…{2,}")
_TRAILING_PAGE = re.compile(r"\s(?:\d+|[ivxlcdm]+)\s*$", re.IGNORECASE)
_BARE_CHAPTER = re.compile(
    rf"^\s*(?:chapter|section|part)\s+(?:\d+(?:\.\d+)*|[ivxlcdm]+|{_NUMBER_WORDS})\s*$",
    re.IGNORECASE,
)

# Headings that end the abstract when they follow it.
FRONT_MATTER = frozenset(
    {
        "keywords",
        "key words",
        "index terms",
        "introduction",
        "general introduction",
        "acknowledgements",
        "acknowledgments",
        "acknowledgement",
        "dedication",
        "declaration",
        "certification",
        "table of contents",
        "contents",
        "list of figures",
        "list of tables",
        "list of acronyms",
        "list of abbreviations",
        "list of acronyms and abbreviations",
        "résumé",
        "resume",
    }
)
REFERENCE_HEADINGS = frozenset({"references", "bibliography", "reference list", "works cited"})


@dataclass(frozen=True, slots=True)
class Line:
    text: str
    # Offsets into the whole normalized text.
    start: int
    end: int


@dataclass(frozen=True, slots=True)
class Location:
    """Where evidence was found, in the same form as extracted spans."""

    page_number: int | None
    start_offset: int
    end_offset: int


@dataclass(frozen=True, slots=True)
class Region:
    start: int
    end: int
    words: int


def normalize_heading(value: str) -> str:
    """The words of a heading, without case, numbering, prefixes or punctuation."""
    text = unicodedata.normalize("NFKC", value).casefold().strip()
    text = _DASHES.sub(" ", text)
    for _ in range(2):  # "Chapter 2: 2.1 Methods" loses both prefixes.
        text = _PREFIX.sub("", text)
        text = _NUMBERING.sub("", text)
    text = _NOT_WORD.sub(" ", text)
    return _SPACES.sub(" ", text).strip()


def lines(text: str) -> list[Line]:
    found: list[Line] = []
    offset = 0
    for raw in text.splitlines(keepends=True):
        line = raw.rstrip("\r\n")
        found.append(Line(line, offset, offset + len(line)))
        offset += len(raw)
    return found


def word_count(text: str) -> int:
    return len(_WORD.findall(text.replace("\f", " ")))


def location(text: str, start: int, end: int, *, paginated: bool) -> Location:
    """Page-relative offsets for a PDF, like extracted spans; whole-text offsets otherwise."""
    if not paginated:
        return Location(None, start, end)
    page_start = 0
    page_number = 1
    search = 0
    while True:
        found = text.find(PAGE_BREAK, search)
        if found == -1 or found >= start:
            break
        page_number += 1
        page_start = found + len(PAGE_BREAK)
        search = page_start
    return Location(page_number, start - page_start, end - page_start)


def _contents_entry(text: str) -> bool:
    """A table-of-contents line: dot leaders, or a trailing page number."""
    if _DOT_LEADERS.search(text):
        return True
    return bool(_TRAILING_PAGE.search(text)) and not _BARE_CHAPTER.match(text)


def _is_heading_candidate(line: Line) -> bool:
    stripped = line.text.strip()
    return 0 < len(stripped) <= HEADING_MAX_CHARACTERS and not _contents_entry(stripped)


def _inline_label(line: Line) -> str | None:
    """The label of a line such as "Keywords: energy, sensors" or "Abstract: This study…"."""
    label, colon, _rest = line.text.partition(":")
    if not colon or not 0 < len(label.strip()) <= INLINE_LABEL_MAX_CHARACTERS:
        return None
    return label


def heading_lines(text: str, titles: Iterable[str]) -> list[Line]:
    """Every line that is one of these headings, tolerantly, or starts with one and a colon."""
    wanted = {normalize_heading(title) for title in titles} - {""}
    found: list[Line] = []
    for line in lines(text):
        if _is_heading_candidate(line) and normalize_heading(line.text) in wanted:
            found.append(line)
            continue
        label = _inline_label(line)
        if label is not None and normalize_heading(label) in wanted:
            found.append(line)
    return found


def _ends_abstract(line: Line) -> bool:
    if not _is_heading_candidate(line):
        return False
    if _KEYWORDS_LINE.match(line.text) or _CHAPTER_LINE.match(line.text):
        return True
    if normalize_heading(line.text) in FRONT_MATTER:
        return True
    return bool(_NUMBERED_HEADING.match(line.text)) and len(line.text.split()) <= 12


def abstract_region(text: str) -> Region | None:
    all_lines = lines(text)
    for index, line in enumerate(all_lines):
        inline = _ABSTRACT_INLINE.match(line.text)
        if inline is not None:
            start = line.start + inline.start("text")
        elif _is_heading_candidate(line) and normalize_heading(line.text) == "abstract":
            start = line.end
        else:
            continue
        end = len(text)
        for following in all_lines[index + 1 :]:
            if _ends_abstract(following):
                end = following.start
                break
        return Region(start, end, word_count(text[start:end]))
    return None


def keywords(text: str) -> tuple[list[str], Region] | None:
    """The keyword list and where it is."""
    all_lines = lines(text)
    for index, line in enumerate(all_lines):
        match = _KEYWORDS_LINE.match(line.text)
        heading_only = (
            match is None
            and _is_heading_candidate(line)
            and normalize_heading(line.text) in {"keywords", "key words", "index terms"}
        )
        if match is None and not heading_only:
            continue
        if match is not None and match.group("items").strip():
            start, end = line.start + match.start("items"), line.end
        else:
            following = next((item for item in all_lines[index + 1 :] if item.text.strip()), None)
            if following is None:
                return None
            start, end = following.start, following.end
        items = [
            item.strip().rstrip(".")
            for item in _ITEM_SEPARATORS.split(text[start:end])
            if item.strip().rstrip(".")
        ]
        return items, Region(start, end, len(items))
    return None


def main_text_region(text: str) -> Region | None:
    all_lines = lines(text)
    start = next(
        (
            line.start
            for line in all_lines
            if _is_heading_candidate(line)
            and (
                normalize_heading(line.text) in {"introduction", "general introduction"}
                or _FIRST_CHAPTER.match(line.text)
            )
        ),
        None,
    )
    if start is None:
        return None
    end = next(
        (
            line.start
            for line in all_lines
            if line.start > start
            and _is_heading_candidate(line)
            and normalize_heading(line.text) in REFERENCE_HEADINGS
        ),
        len(text),
    )
    return Region(start, end, word_count(text[start:end]))
