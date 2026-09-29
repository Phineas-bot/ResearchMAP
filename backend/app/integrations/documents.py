"""Replaceable, sandbox-facing document extraction contract."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, Protocol


@dataclass(frozen=True, slots=True)
class ExtractedPage:
    number: int
    text: str


@dataclass(frozen=True, slots=True)
class ExtractedDocument:
    kind: Literal["pdf", "docx"]
    pages: tuple[ExtractedPage, ...]
    text: str | None
    warnings: tuple[str, ...]


class DocumentParserFailure(Exception):
    """A sanitized parser outcome; unsafe implementation details are discarded."""

    def __init__(self, code: str, *, retryable: bool) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = retryable


class DocumentParser(Protocol):
    name: str
    version: str

    @property
    def configuration(self) -> Mapping[str, object]: ...

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument: ...


__all__ = [
    "DocumentParser",
    "DocumentParserFailure",
    "ExtractedDocument",
    "ExtractedPage",
]
