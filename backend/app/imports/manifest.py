"""The ``researchmap-import-v1`` manifest: one JSON document describing a batch.

Parsing is strict and structural. A manifest that is not well formed is refused whole,
with field errors; content questions (files, people, areas, duplicates) belong to the
validation report, which the research administrator can resolve record by record.
"""

import hashlib
import json
import re
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

SCHEMA_VERSION = "researchmap-import-v1"
MAX_RECORDS = 500

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_lower=True, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    ),
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Person(_Strict):
    name: Annotated[Text, StringConstraints(max_length=200)]
    email: Email


class Document(_Strict):
    filename: Annotated[Text, StringConstraints(max_length=255)]
    sha256: Annotated[str, StringConstraints(to_lower=True, pattern=r"^[0-9a-fA-F]{64}$")]


class ManifestRecord(_Strict):
    source_id: Annotated[
        str,
        StringConstraints(strip_whitespace=True, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,119}$"),
    ]
    research_type: Literal["BSC_PROJECT", "MASTERS_THESIS", "FACULTY_RESEARCH"]
    title: Annotated[Text, StringConstraints(max_length=300)]
    abstract: Annotated[str, StringConstraints(strip_whitespace=True, max_length=5000)] | None = (
        None
    )
    keywords: Annotated[
        tuple[Annotated[Text, StringConstraints(max_length=100)], ...], Field(max_length=20)
    ] = ()
    academic_year: Annotated[str, StringConstraints(pattern=r"^\d{4}/\d{4}$")]
    status: Literal["completed", "archived"]
    lead: Person
    co_researchers: Annotated[tuple[Person, ...], Field(max_length=10)] = ()
    supervisor: Person | None = None
    research_areas: Annotated[
        tuple[Annotated[Text, StringConstraints(max_length=160)], ...], Field(max_length=10)
    ] = ()
    document: Document

    @model_validator(mode="after")
    def _consistent(self) -> "ManifestRecord":
        start, end = (int(part) for part in self.academic_year.split("/"))
        if end != start + 1:
            raise ValueError("academic_year must name two consecutive years, such as 2019/2020")
        emails = [self.lead.email, *(person.email for person in self.co_researchers)]
        if len(set(emails)) != len(emails):
            raise ValueError("the lead and co-researchers must be different people")
        return self


class Manifest(_Strict):
    schema_: Literal["researchmap-import-v1"] = Field(alias="schema")
    records: Annotated[tuple[ManifestRecord, ...], Field(min_length=1, max_length=MAX_RECORDS)]

    @model_validator(mode="after")
    def _unique_sources(self) -> "Manifest":
        seen: set[str] = set()
        for record in self.records:
            if record.source_id in seen:
                raise ValueError(f"source_id {record.source_id} appears more than once")
            seen.add(record.source_id)
        return self


class ManifestRejected(Exception):
    def __init__(self, errors: list[dict[str, str]]) -> None:
        super().__init__("The manifest is not a valid researchmap-import-v1 document.")
        self.errors = errors


def manifest_sha256(document: Any) -> str:
    """Digest of the manifest's canonical JSON, so key order and spacing don't matter."""
    encoded = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(encoded.encode()).hexdigest()


def parse_manifest(document: Any) -> Manifest:
    try:
        return Manifest.model_validate(document)
    except ValidationError as error:
        errors = [
            {
                "field": "manifest." + ".".join(str(part) for part in item["loc"]),
                "message": str(item["msg"]).removeprefix("Value error, "),
            }
            for item in error.errors(include_url=False, include_input=False)
        ]
        raise ManifestRejected(errors[:50]) from error


_PUNCTUATION = re.compile(r"[^\w\s]")


def normalized_title(title: str) -> str:
    """Case, punctuation and spacing do not make two titles different."""
    return " ".join(_PUNCTUATION.sub(" ", title.casefold()).split())
