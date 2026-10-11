"""Sentence-sized pieces of a submission's main text, for paraphrase similarity (RM-106).

Deterministic and pure: the same normalized text always gives the same pieces.

- **Main text.** From the first introduction or first-chapter heading (English or
  French) to the references or bibliography heading. Without an introduction heading the
  whole text is used, still ending at the references.
- **Paragraphs** end at blank lines, page breaks and heading-like lines, so a piece is
  always on one page and has one location.
- **Pieces** are sentences. A short sentence joins the next one, up to two sentences, so
  that "It failed." still carries meaning.
- **Not compared:** headings, figure and table captions, pieces of fewer than
  ``MIN_WORDS`` words and pieces that are mostly numbers or symbols. Approved templates
  and boilerplate shared across the corpus are removed later, when the corpus is known.
"""

import hashlib
import re
import unicodedata
from dataclasses import dataclass

from app.quality_integrity.document_text import (
    PAGE_BREAK,
    heading_candidates,
    lines,
    locations,
    normalize_heading,
)

MIN_WORDS = 6
# Shorter sentences join the next one.
JOIN_BELOW_WORDS = 12
MAX_SENTENCES = 2
MAX_CHARACTERS = 700

_INTRODUCTIONS = frozenset({"introduction", "general introduction", "introduction générale"})
_FIRST_CHAPTER = re.compile(r"^\s*(?:chapter|chapitre)\s+(?:1|one|i|un|premier)\b", re.I)
_REFERENCES = frozenset(
    {
        "references",
        "bibliography",
        "reference list",
        "works cited",
        "références",
        "références bibliographiques",
        "bibliographie",
        "webographie",
    }
)
HEADING_MAX_WORDS = 12
_NUMBERED = re.compile(
    r"^(?:(?:chapter|chapitre|section|part|partie|appendix|annexe)\s+\S+"
    r"|\d+(?:\.\d+)*\.?\s|[ivxlcdm]+[.)]\s)",
    re.I,
)
_CAPTION = re.compile(r"^\s*(?:fig(?:ure)?|table|tableau|graph(?:ique)?|source)\.?\s*\d", re.I)
_WORD = re.compile(r"[^\W\d_]+(?:['’-][^\W\d_]+)*")
_TOKEN = re.compile(r"\w+")
_HYPHENATED_BREAK = re.compile(r"(\w)-\n(\w)")
_SPACES = re.compile(r"\s+")
# A sentence ends at . ! ? (and closing quotes or brackets) before whitespace and a
# capital, digit or opening quote; common abbreviations do not end sentences.
_SENTENCE_END = re.compile(r"[.!?]+[\"'’”»)\]]*(?=\s+[\"'“«(\[]?[A-ZÀ-Ý0-9])")
_ABBREVIATIONS = frozenset(
    {
        "e.g",
        "i.e",
        "etc",
        "et al",
        "fig",
        "figs",
        "eq",
        "no",
        "nos",
        "vol",
        "pp",
        "p",
        "dr",
        "mr",
        "mrs",
        "ms",
        "prof",
        "st",
        "vs",
        "cf",
        "approx",
        "dept",
        "univ",
        "ch",
        "sec",
        "tab",
        "réf",
        "env",
        "nb",
        "mme",
        "mlle",
        "m",
    }
)
_FRENCH = frozenset(
    {
        "le",
        "la",
        "les",
        "des",
        "du",
        "un",
        "une",
        "et",
        "est",
        "sont",
        "dans",
        "pour",
        "avec",
        "sur",
        "par",
        "qui",
        "que",
        "pas",
        "ce",
        "cette",
        "ces",
        "au",
        "aux",
        "nous",
        "leur",
        "été",
        "entre",
        "ont",
        "être",
        "plus",
    }
)
_ENGLISH = frozenset(
    {
        "the",
        "of",
        "and",
        "is",
        "are",
        "in",
        "for",
        "with",
        "on",
        "by",
        "which",
        "that",
        "not",
        "this",
        "these",
        "to",
        "was",
        "were",
        "we",
        "their",
        "been",
        "between",
        "have",
        "has",
        "be",
        "from",
        "more",
        "an",
        "it",
    }
)


@dataclass(frozen=True, slots=True)
class Piece:
    ordinal: int
    # The piece as read: line breaks and hyphenated line ends joined.
    text: str
    # Offsets into the whole normalized text, and the same span as a page location.
    start: int
    end: int
    page_number: int | None
    page_start: int
    page_end: int
    # SHA-256 of the lower-cased words only: equal for the same wording.
    normalized_sha256: str
    language: str


def normalized_words(text: str) -> list[str]:
    return _TOKEN.findall(unicodedata.normalize("NFKC", text).casefold())


def normalized_digest(text: str) -> str:
    return hashlib.sha256(" ".join(normalized_words(text)).encode()).hexdigest()


def guess_language(text: str) -> str:
    """ "en", "fr" or "und" from common function words; good enough to note a translation."""
    tokens = normalized_words(text)
    french = sum(token in _FRENCH for token in tokens)
    english = sum(token in _ENGLISH for token in tokens)
    if french == english or max(french, english) < 2:
        return "und"
    return "fr" if french > english else "en"


def _main_region(text: str) -> tuple[int, int]:
    all_lines = lines(text)
    candidates = heading_candidates(all_lines)
    headed = [
        (line, normalize_heading(line.text))
        for line, candidate in zip(all_lines, candidates, strict=True)
        if candidate
    ]
    start = next(
        (
            line.start
            for line, heading in headed
            if heading in _INTRODUCTIONS or _FIRST_CHAPTER.match(line.text)
        ),
        0,
    )
    end = next(
        (line.start for line, heading in headed if line.start > start and heading in _REFERENCES),
        len(text),
    )
    return start, end


def _paragraphs(text: str, start: int, end: int) -> list[tuple[int, int]]:
    """Spans of running text inside the region, split at blank lines, pages and headings."""
    all_lines = lines(text)
    candidates = heading_candidates(all_lines)
    found: list[tuple[int, int]] = []
    current: tuple[int, int] | None = None
    for line, candidate in zip(all_lines, candidates, strict=True):
        if line.end <= start or line.start >= end:
            continue
        blank = not line.text.strip() or "\f" in line.text
        if blank or (candidate and _looks_like_heading(line.text)) or _CAPTION.match(line.text):
            if current is not None:
                found.append(current)
                current = None
            continue
        line_start = max(line.start, start)
        line_end = min(line.end, end)
        current = (current[0], line_end) if current is not None else (line_start, line_end)
    if current is not None:
        found.append(current)
    return found


def _looks_like_heading(text: str) -> bool:
    """A short line that doesn't end a sentence and is numbered or mostly capitalised.

    Wrapped lines of running text are rarely either, so they stay in their paragraph.
    """
    stripped = text.strip()
    words = _WORD.findall(stripped)
    if not words or len(words) > HEADING_MAX_WORDS or stripped[-1] in ".,;?!":
        return False
    if _NUMBERED.match(stripped):
        return True
    long_words = [word for word in words if len(word) > 3]
    capitalised = sum(word[0].isupper() for word in long_words)
    return bool(long_words) and capitalised >= 0.6 * len(long_words)


def _ends_abbreviation(text: str) -> bool:
    words = text.rstrip(".!?\"'’”»)]").rsplit(None, 2)
    if not words:
        return False
    last = words[-1].casefold()
    two = " ".join(words[-2:]).casefold() if len(words) > 1 else last
    return last in _ABBREVIATIONS or two in _ABBREVIATIONS or (len(last) == 1 and last.isalpha())


def _sentences(text: str, start: int, end: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    begin = start
    for match in _SENTENCE_END.finditer(text, start, end):
        if _ends_abbreviation(text[begin : match.start()]):
            continue
        spans.append((begin, match.end()))
        begin = match.end()
        while begin < end and text[begin].isspace():
            begin += 1
    if begin < end and text[begin:end].strip():
        spans.append((begin, end))
    return spans


def _readable(raw: str) -> str:
    return _SPACES.sub(" ", _HYPHENATED_BREAK.sub(r"\1\2", raw)).strip()


def _worth_comparing(text: str) -> bool:
    words = _WORD.findall(text)
    if len(words) < MIN_WORDS:
        return False
    letters = sum(character.isalpha() for character in text)
    return letters >= 0.5 * len(text)


def pieces(text: str, *, paginated: bool) -> list[Piece]:
    region_start, region_end = _main_region(text)
    found: list[Piece] = []
    for paragraph_start, paragraph_end in _paragraphs(text, region_start, region_end):
        group: list[tuple[int, int]] = []
        for sentence in _sentences(text, paragraph_start, paragraph_end):
            group.append(sentence)
            span_text = text[group[0][0] : group[-1][1]]
            if (
                len(_WORD.findall(span_text)) >= JOIN_BELOW_WORDS
                or len(group) >= MAX_SENTENCES
                or len(span_text) >= MAX_CHARACTERS
            ):
                found.extend(_piece(text, group, len(found), paginated=paginated))
                group = []
        if group:
            found.extend(_piece(text, group, len(found), paginated=paginated))
    return [
        Piece(
            ordinal,
            item.text,
            item.start,
            item.end,
            item.page_number,
            item.page_start,
            item.page_end,
            item.normalized_sha256,
            item.language,
        )
        for ordinal, item in enumerate(found, start=1)
    ]


def _piece(
    text: str, group: list[tuple[int, int]], ordinal: int, *, paginated: bool
) -> list[Piece]:
    start, end = group[0][0], group[-1][1]
    readable = _readable(text[start:end])[: MAX_CHARACTERS * 2]
    if not _worth_comparing(readable):
        return []
    assert PAGE_BREAK not in text[start:end]
    [location] = locations(text, start, end, paginated=paginated)
    return [
        Piece(
            ordinal,
            readable,
            start,
            end,
            location.page_number,
            location.start_offset,
            location.end_offset,
            normalized_digest(readable),
            guess_language(readable),
        )
    ]


def word_overlap(left: str, right: str) -> float:
    """How much of the wording two pieces share, from 0 to 1, ignoring case and punctuation.

    The ratio of matching words in order (difflib), so a copied sentence with a few
    changed words stays high while the same words reordered into another claim drops.
    """
    from difflib import SequenceMatcher

    return SequenceMatcher(
        None, normalized_words(left), normalized_words(right), autojunk=False
    ).ratio()


__all__ = [
    "JOIN_BELOW_WORDS",
    "MAX_CHARACTERS",
    "MAX_SENTENCES",
    "MIN_WORDS",
    "Piece",
    "guess_language",
    "normalized_digest",
    "normalized_words",
    "pieces",
    "word_overlap",
]
