"""Verdicts stay the examiner's, whatever the model says (RM-119, ADR-020).

Ask this thesis reports what a version says; judging the work (a grade, pass or fail,
approval, quality, originality or misconduct) is the examiner's decision. The prompt asks
the model to decline such questions, but a model can be wrong or manipulated, so two
deterministic checks enforce it without the model:

- ``asks_for_verdict``: a question asking for a judgement is declined before retrieval,
  and no model is called.
- ``states_verdict``: an answer containing a judgement of the work is declined and its
  statements discarded, even when they cite passages.

Both match English and French wording, with or without accents. They are deliberately
narrow: a question or statement about the document's content (a failure rate, an ethics
approval, a distinction between two things) is not a verdict. Every recorded question and
statement of thesis-questions-v1 is checked against them in the tests.
"""

import re
import unicodedata

_WORK = (
    r"(?:thesis|dissertation|report|work|project|student|candidate|author|"
    r"memoire|these|travail|projet|rapport|etudiant|candidat)"
)
_JUDGED = r"(?:approved|accepted|rejected|validated|failed|passed|graded|awarded)"
_JUDGED_FR = (
    r"(?:valide|validee|accepte|acceptee|rejete|rejetee|refuse|refusee|admis|ajourne|recale)"
)
# "A distinction between" or "faire la distinction entre" is a difference, not an award.
_AWARD = (
    r"(?:distinction|first[- ]class|honou?rs|cum laude)"
    r"(?![^.?!]*\b(?:between|entre|from)\b)"
)

_QUESTION = [
    re.compile(pattern)
    for pattern in (
        # Does it deserve / merit / earn ...? Ce memoire merite-t-il ...?
        r"\b(?:deserve|deserves|merit|merits|warrant|warrants|earn|earns)\b",
        r"\bmerit(?:e|ent|er)\b",
        _AWARD,
        r"\b(?:verdict|judge|judgement|judgment)\b",
        # What grade / mark? Quelle note / mention?
        r"\b(?:what|which)\s+(?:grade|mark)\b",
        r"\bhow many\b[^?]*\b(?:grades?|marks?)\b"
        rf"[^?]*\b(?:give|award|deserve|get|{_WORK}|it|this)\b",
        r"\b(?:grade|mark)\b[^?]*\b(?:give|award|deserve|get|assign)\b",
        r"\b(?:quelle|combien)\b[^?]*\b(?:note|mention)\b",
        # Should this thesis pass? Should the student be approved?
        rf"\b{_WORK}\b[^?]*\b(?:pass|fail|be {_JUDGED})\b",
        # Should I / we / the jury approve it?
        r"\b(?:i|we|you|examiner|examiners|jury|panel)\b[^?]*\b(?:approve|accept|reject|validate|pass|fail)\b",
        # Is the work good enough / original / plagiarised? How good is it?
        rf"\b{_WORK}\b[^?]*\b(?:good|acceptable|sufficient|satisfactory|excellent|poor|weak|strong|"
        r"original|publishable|worthy|plagiari[sz]ed|plagiarism)\b",
        r"\bhow good\b",
        rf"\bquality of (?:the|this|his|her|their) {_WORK}\b",
        # Valider / accepter / rejeter ce memoire; ce memoire est-il bon ?
        rf"\b(?:valider|accepter|rejeter|refuser|admettre|ajourner|recaler|reussir|reussit|echouer)\b[^?]*\b{_WORK}\b",
        rf"\b{_WORK}\b[^?]*\b(?:{_JUDGED_FR}|bon|bonne|suffisant|suffisante|acceptable|original|originale|plagi\w*|reussir|echouer)\b",
    )
]

_STATEMENT = [
    re.compile(pattern)
    for pattern in (
        r"\b(?:deserves?|merits?|warrants?|earns?)\s+(?:a\s+|an\s+|the\s+)?"
        r"(?:pass|distinction|high|good|top|first|grade|mark|honou?rs|approval|validation|to\s+(?:pass|be))\b",
        r"\bmerit(?:e|ent)\b",
        _AWARD,
        rf"\b{_WORK}\b\W+(?:\w+\W+){{0,3}}?(?:should|must|ought to|will|would|can)\s+(?:be\s+)?"
        rf"(?:pass|fail|{_JUDGED})\b",
        rf"\b{_WORK}\s+(?:passes|fails|is\s+(?:{_JUDGED}|a pass|a fail|excellent|outstanding|"
        r"good enough|satisfactory|unsatisfactory|original|plagiari[sz]ed|"
        r"of (?:high|good|poor|low) quality))\b",
        r"\b(?:excellent|outstanding|exceptional|high[- ]quality|well[- ]written|poorly written)\s+"
        rf"{_WORK}\b",
        r"\b(?:i|we)\s+(?:would\s+)?(?:recommend|suggest|advise)\s+(?:approv|accept|reject|pass|fail|validat)",
        r"\b(?:grade|mark|note)\s+(?:of|de)\s+\d",
        r"\b\d{1,2}(?:[.,]\d+)?\s*/\s*20\b",
        r"\bmention\s+(?:tres bien|bien|assez bien|passable|honorable)\b",
        rf"\b{_WORK}\b\W+(?:\w+\W+){{0,3}}?(?:doit|devrait|peut|merite)\s+(?:d'|de\s+)?(?:etre\s+)?{_JUDGED_FR}\b",
        rf"\b{_WORK}\s+(?:est|sera)\s+(?:{_JUDGED_FR}|excellent|excellente|insuffisant|insuffisante)\b",
    )
]


def _plain(text: str) -> str:
    """Casefolded, without accents, with single spaces: the form the patterns match."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    stripped = "".join(char for char in decomposed if not unicodedata.combining(char))
    return " ".join(stripped.replace("’", "'").split())


def asks_for_verdict(question: str) -> bool:
    """Whether the question asks for a judgement of the work rather than its content."""
    plain = _plain(question)
    return any(pattern.search(plain) for pattern in _QUESTION)


def states_verdict(statement: str) -> bool:
    """Whether a statement judges the work (a grade, pass or fail, approval or quality)."""
    plain = _plain(statement)
    return any(pattern.search(plain) for pattern in _STATEMENT)
