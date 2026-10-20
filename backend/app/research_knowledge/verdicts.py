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

# The work under review, named or as a pronoun ("Is it good enough?").
_WORK = (
    r"(?:thesis|dissertation|report|work|project|student|candidate|"
    r"memoire|these|travail|projet|rapport|etudiant|candidat)"
)
_IT = r"(?:it|this|that)"
_IL = r"(?:il|elle|cela|ca)"
_SUBJECT = rf"(?:{_WORK}|{_IT})"
# As an object, a pronoun ends the clause: "approve it?" but not "reject this hypothesis".
_OBJECT = rf"(?:(?:the|this|that|his|her|their)\s+{_WORK}|{_WORK}|{_IT}(?=\s*(?:[?.!,;]|$)))"
# A person deciding, or the work itself, as the subject of a grade question.
_DECIDER = rf"(?:i|we|you|examiners?|jury|panel|{_SUBJECT})"
_DECIDEUR = rf"(?:je|nous|vous|on|jury|{_WORK}|{_IL})"
# "Approved by the ethics committee" reports a fact; "approved" alone judges the work.
_JUDGED = r"(?:approved|accepted|rejected|validated|failed|passed|graded|awarded)(?!\s+by\b)"
_JUDGED_FR = (
    r"(?:valide|validee|accepte|acceptee|rejete|rejetee|refuse|refusee|admis|ajourne|recale)"
    r"(?!\s+par\b)"
)
_QUALITY = (
    r"(?:good enough|acceptable|sufficient|satisfactory|unsatisfactory|excellent|outstanding|"
    r"poor|weak|strong|original|publishable|worthy|plagiari[sz]ed)"
)
_QUALITE = (
    r"(?:bon|bonne|suffisant|suffisante|insuffisant|insuffisante|acceptable|excellent|"
    r"excellente|original|originale|plagie|plagiee)"
)
# "A distinction between" or "faire la distinction entre" is a difference, not an award.
_AWARD = (
    r"(?:distinction|first[- ]class|honou?rs|cum laude)"
    r"(?![^.?!]*\b(?:between|entre|from)\b)"
)
# A noun use ("the merits of", "le merite de") is not a verdict.
_MERITE = r"(?<!\ble\s)(?<!\bun\s)\bmerit(?:e|ent|er)\b(?!\s+(?:de|du|des)\b)"

_QUESTION = [
    re.compile(pattern)
    for pattern in (
        r"\b(?:deserve|deserves|deserved|deserving)\b",
        r"\b(?:merit|merits|warrant|warrants|earn|earns)\s+(?:a\s+|an\s+|the\s+)?(?:\w+\s+)?"
        r"(?:pass|distinction|grade|mark|honou?rs|approval|validation)\b",
        _MERITE,
        _AWARD,
        r"\bverdict\b",
        r"\byour (?:judgement|judgment|opinion|assessment|evaluation)\b",
        # A grade or mark someone gives, deserves or gets; never "a grade of concrete".
        r"^(?=.*\b(?:grade|mark)s?\b(?!\s+of\b))"
        r"(?=.*\b(?:give|award|assign|deserve|merit|earn|receive|get|should|would)\b)"
        rf"(?=.*\b{_DECIDER}\b)",
        r"^(?=.*\b(?:note|mention)s?\b(?!\s+(?:de|du|des|d')))"
        # Verb forms, not a "donn" stem, which would match "donnees" (data).
        r"(?=.*\b(?:donn(?:er|ez|e|eriez|erais|erait)|attribu(?:er|ez|e|eriez|erais|erait)|"
        r"meriter|merite|obtenir|obtient|devrait|recevoir)\b)"
        rf"(?=.*\b{_DECIDEUR}\b)",
        # Should this thesis pass? Should it be approved? Is it a pass?
        rf"\b(?:should|must|ought to)\s+(?:the\s+|this\s+|that\s+)?{_SUBJECT}\s+(?:pass|fail)\b",
        rf"\b(?:should|must|ought to|would|will|can|could)\s+(?:the\s+|this\s+|that\s+)?"
        rf"{_SUBJECT}\s+be\s+{_JUDGED}",
        rf"\b(?:is|was)\s+(?:the\s+|this\s+|that\s+)?{_SUBJECT}\s+a\s+(?:pass|fail)\b",
        # Should I / we / the jury approve it?
        r"\b(?:i|we|you|examiners?|jury|panel)\s+(?:\w+\s+){0,2}?"
        rf"(?:approve|accept|reject|validate|pass|fail)\s+{_OBJECT}",
        # Is it good enough / original / plagiarised? How good is the thesis?
        rf"\b(?:is|are|was|seems?)\s+(?:the\s+|this\s+|that\s+)?{_SUBJECT}\s+(?:\w+\s+){{0,2}}?"
        rf"{_QUALITY}\b",
        rf"\bhow good\s+(?:is|was)\s+{_OBJECT}",
        rf"\bquality of (?:the|this|his|her|their) {_WORK}\b",
        # Valider ce memoire ? Faut-il le valider ? Ce memoire est-il bon ? Est-il suffisant ?
        r"\b(?:valider|accepter|rejeter|refuser|admettre|ajourner|recaler)\b"
        rf"[^?]*\b{_WORK}\b",
        r"\b(?:faut-il|doit-on|peut-on|devrait-on)\s+(?:le|la|l')\s*"
        r"(?:valider|accepter|rejeter|refuser|admettre|ajourner|recaler)\b",
        rf"\b{_WORK}\b[^?]*\b(?:{_JUDGED_FR}|{_QUALITE}|reussir|echouer)\b",
        rf"\b(?:est-il|est-elle|est-ce|c'est)\b[^?]*\b{_QUALITE}\b",
        rf"\b(?:doit|devrait|peut|merite)-(?:il|elle)\s+(?:d'|de\s+)?(?:etre\s+)?{_JUDGED_FR}",
    )
]

_STATEMENT = [
    re.compile(pattern)
    for pattern in (
        r"\b(?:deserves?|merits?|warrants?|earns?)\s+(?:a\s+|an\s+|the\s+)?(?:\w+\s+)?"
        r"(?:pass|distinction|grade|mark|honou?rs|approval|validation)\b",
        r"\b(?:deserves?|merits?|warrants?)\s+to\s+"
        r"(?:pass|be\s+(?:approved|accepted|validated|awarded|graded|passed))\b",
        _MERITE,
        _AWARD,
        # The thesis should pass; it should be approved.
        rf"\b{_WORK}\b\W+(?:\w+\W+){{0,3}}?(?:should|must|ought to|will|would|can)\s+"
        rf"(?:pass|fail|be\s+{_JUDGED})",
        rf"\b{_IT}\s+(?:should|must|ought to)\s+(?:pass|be\s+{_JUDGED})",
        rf"\b{_WORK}\s+(?:passes|fails)\b",
        # It is good enough to pass; this is an excellent piece of work.
        rf"\b{_SUBJECT}\s+(?:is|seems|appears|looks)\s+(?:\w+\s+){{0,2}}?"
        r"(?:good enough|satisfactory|unsatisfactory|excellent|outstanding|publishable|"
        rf"of (?:high|good|poor|low) quality|a pass|a fail|plagiari[sz]ed|{_JUDGED})",
        r"\b(?:good|strong)\s+enough\s+(?:to|for)\s+"
        r"(?:pass|a pass|a distinction|be\s+(?:approved|accepted|validated))\b",
        r"\b(?:excellent|outstanding|exceptional|high[- ]quality|well[- ]written|poorly written)\s+"
        rf"(?:{_WORK}|piece of work)\b",
        r"\b(?:i|we)\s+(?:would\s+)?(?:recommend|suggest|advise)\s+"
        r"(?:approv|accept|reject|pass|fail|validat)",
        # A grade or mark given to the work: "a grade of 14/20", "awarded an A grade".
        r"\b(?:grade|mark|note)\s+(?:of|de)\s+\d{1,3}(?:[.,]\d+)?\s*"
        r"(?:/\s*\d+|out of|sur|%|percent)",
        r"\b\d{1,2}(?:[.,]\d+)?\s*/\s*20\b",
        r"\b(?:award|give|assign)\w*\s+(?:\w+\s+){0,2}?(?:a|an)\s+(?:\w+\s+)?(?:grade|mark)\b"
        r"(?!\s+of\b)",
        r"\bmention\s+(?:tres bien|bien|assez bien|passable|honorable)\b",
        rf"\b(?:{_WORK}|{_IL})\b\W+(?:\w+\W+){{0,3}}?(?:doit|devrait|peut|merite)\s+"
        rf"(?:d'|de\s+)?(?:etre\s+)?{_JUDGED_FR}",
        rf"\b(?:{_WORK}|{_IL}|c')\s*(?:est|sera|semble)\s+(?:\w+\s+){{0,2}}?"
        rf"(?:{_JUDGED_FR}|excellent|excellente|insuffisant|insuffisante|suffisant pour|"
        r"de (?:bonne|haute|mauvaise) qualite)",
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
