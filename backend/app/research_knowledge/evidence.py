"""How a related-work check turns similarities into ranked, explained matches.

Everything here is deterministic and versioned:

- ``PREPROCESSING_VERSION`` covers the text that is embedded. Changing it creates a
  new index version.
- ``RANKING_VERSION`` covers the score, the order, the shared terms and keywords.

Similarity is the cosine similarity of unit-length embeddings, floored at 0. It
measures closeness of meaning; it is not a share of copied text and it has no pass
mark. Nothing here turns a score into a label or a decision.
"""

import re
import unicodedata
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

PREPROCESSING_VERSION = "proposal-text-v1"
RANKING_VERSION = "overlap-ranking-v1"
MAX_MATCHES = 5
TOPIC_WEIGHT = 0.6
METHOD_WEIGHT = 0.3
KEYWORD_WEIGHT = 0.1
MAX_TERMS = 4


def normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split()))


def topic_text(title: str, abstract: str) -> str:
    """Title and abstract, the text that topic similarity compares."""
    parts = [normalize_text(part) for part in (title, abstract)]
    return ". ".join(part.rstrip(".") for part in parts if part)


def method_text(methodology_summary: str) -> str:
    return normalize_text(methodology_summary)


def similarity(cosine: float) -> float:
    return max(0.0, min(1.0, cosine))


def normalized_keywords(keywords: Iterable[str]) -> list[str]:
    seen: dict[str, None] = {}
    for keyword in keywords:
        key = normalize_text(keyword).casefold()
        if key:
            seen.setdefault(key)
    return list(seen)


def keyword_overlap(target: Iterable[str], other: Iterable[str]) -> tuple[list[str], float]:
    """Keywords both revisions use, in the target's order, and their Jaccard overlap."""
    mine = normalized_keywords(target)
    theirs = set(normalized_keywords(other))
    shared = [keyword for keyword in mine if keyword in theirs]
    union = len(set(mine) | theirs)
    return shared, (len(shared) / union if union else 0.0)


# Words that never make a term and split two-word terms: function words, and words
# every proposal uses.
_STOP_WORDS = frozenset(
    [
        "a",
        "about",
        "above",
        "across",
        "after",
        "again",
        "against",
        "aim",
        "aims",
        "all",
        "also",
        "although",
        "am",
        "among",
        "an",
        "and",
        "any",
        "are",
        "around",
        "as",
        "at",
        "based",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "beyond",
        "both",
        "but",
        "by",
        "can",
        "cannot",
        "case",
        "cases",
        "compare",
        "compared",
        "compares",
        "could",
        "despite",
        "develop",
        "developed",
        "developing",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "either",
        "else",
        "etc",
        "even",
        "ever",
        "every",
        "existing",
        "few",
        "find",
        "findings",
        "finds",
        "focus",
        "focuses",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "however",
        "i",
        "if",
        "in",
        "into",
        "investigate",
        "investigates",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "least",
        "less",
        "make",
        "makes",
        "may",
        "me",
        "might",
        "more",
        "most",
        "much",
        "must",
        "my",
        "myself",
        "neither",
        "new",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "one",
        "only",
        "onto",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "paper",
        "per",
        "project",
        "projects",
        "proposal",
        "propose",
        "proposed",
        "proposes",
        "rather",
        "research",
        "result",
        "results",
        "same",
        "several",
        "she",
        "should",
        "show",
        "shows",
        "since",
        "so",
        "some",
        "studies",
        "study",
        "such",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "thesis",
        "they",
        "this",
        "those",
        "through",
        "thus",
        "to",
        "too",
        "toward",
        "towards",
        "under",
        "until",
        "up",
        "upon",
        "us",
        "use",
        "used",
        "uses",
        "using",
        "very",
        "via",
        "was",
        "way",
        "ways",
        "we",
        "were",
        "what",
        "when",
        "where",
        "whereas",
        "whether",
        "which",
        "while",
        "who",
        "whom",
        "whose",
        "why",
        "will",
        "with",
        "within",
        "without",
        "work",
        "works",
        "would",
        "yet",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    ]
)
# Nouns too general to show alone that still make a term with a specific word before
# or after them, as in "sentiment analysis" or "data collection".
_WEAK_WORDS = frozenset(
    [
        "analyse",
        "analyses",
        "analysis",
        "analyze",
        "application",
        "applications",
        "approach",
        "approaches",
        "data",
        "design",
        "development",
        "evaluation",
        "framework",
        "method",
        "methods",
        "methodology",
        "model",
        "models",
        "platform",
        "system",
        "systems",
        "tool",
        "tools",
    ]
)
_CLAUSE = re.compile(r"[.;:,!?()\[\]{}\"“”]+")
_WORD = re.compile(r"[^\W\d_][\w'’-]*")
_POSSESSIVE = re.compile(r"['’]s$")


def _stem(word: str) -> str:
    if len(word) > 5 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def _display(word: str) -> str:
    # Keep acronyms and names written with inner capitals; lower-case the rest.
    if (len(word) > 1 and word.isupper()) or any(char.isupper() for char in word[1:]):
        return word
    return word.lower()


def _terms(text: str) -> dict[str, str]:
    """Candidate terms in order of first appearance: stem key to displayed form."""
    terms: dict[str, str] = {}
    for clause in _CLAUSE.split(text):
        words = [
            _POSSESSIVE.sub("", match.group().strip("'’-")) for match in _WORD.finditer(clause)
        ]
        words = [word for word in words if word]
        lowered = [word.casefold() for word in words]
        keys = [_stem(word) for word in lowered]
        for index, word in enumerate(lowered):
            if word in _STOP_WORDS:
                continue
            following = index + 1
            if following < len(words):
                pair = (word, lowered[following])
                if pair[1] not in _STOP_WORDS and not (
                    pair[0] in _WEAK_WORDS and pair[1] in _WEAK_WORDS
                ):
                    terms.setdefault(
                        f"{keys[index]} {keys[following]}",
                        f"{_display(words[index])} {_display(words[following])}",
                    )
            if word not in _WEAK_WORDS and len(word) >= 4:
                terms.setdefault(keys[index], _display(words[index]))
    return terms


def shared_terms(target: str, other: str, *, limit: int = MAX_TERMS) -> list[str]:
    """Terms both texts use, as the target writes them: two-word terms first, then single
    words those do not already cover, each in the target's order."""
    mine = _terms(target)
    theirs = _terms(other)
    pairs = [key for key in mine if " " in key and key in theirs]
    covered = {part for key in pairs for part in key.split(" ")}
    singles = [key for key in mine if " " not in key and key in theirs and key not in covered]
    return [mine[key] for key in (pairs + singles)[:limit]]


@dataclass(frozen=True, slots=True)
class Candidate:
    version_id: UUID
    proposal_id: UUID
    saved_at: datetime
    topic_similarity: float | None
    method_similarity: float | None
    keyword_overlap: float

    @property
    def score(self) -> float:
        return (
            TOPIC_WEIGHT * (self.topic_similarity or 0.0)
            + METHOD_WEIGHT * (self.method_similarity or 0.0)
            + KEYWORD_WEIGHT * self.keyword_overlap
        )


def rank(candidates: Sequence[Candidate], *, limit: int = MAX_MATCHES) -> list[Candidate]:
    """Highest score first; ties go to the newer revision, then the lower identifier."""
    return sorted(
        candidates,
        key=lambda candidate: (
            -round(candidate.score, 9),
            -candidate.saved_at.timestamp(),
            str(candidate.version_id),
        ),
    )[:limit]
