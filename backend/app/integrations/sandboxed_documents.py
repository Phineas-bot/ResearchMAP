"""Filesystem request/result adapter for the isolated document parser service."""

import json
import os
import time
from collections.abc import Mapping
from pathlib import Path
from uuid import UUID

from app.integrations.documents import (
    DocumentParserFailure,
    ExtractedDocument,
    ExtractedPage,
)

_SAFE_CODES = frozenset(
    {
        "parser_timeout",
        "parser_unavailable",
        "unsupported_document",
        "unsafe_document",
        "page_limit_exceeded",
        "text_limit_exceeded",
        "invalid_parser_output",
    }
)


class SandboxedDocumentParser:
    name = "researchmap-isolated-parser"
    version = "pypdf-6.19.0+docx-stdlib-v1"

    def __init__(
        self,
        request_path: Path,
        result_path: Path,
        *,
        timeout_seconds: float,
        max_pages: int,
        max_text_characters: int,
        max_output_bytes: int,
    ) -> None:
        self.request_path = request_path
        self.result_path = result_path
        self.timeout_seconds = timeout_seconds
        self.max_output_bytes = max_output_bytes
        self.configuration: Mapping[str, object] = {
            "timeout_seconds": timeout_seconds,
            "max_pages": max_pages,
            "max_text_characters": max_text_characters,
            "max_output_bytes": max_output_bytes,
        }

    def extract(self, storage_id: str, media_type: str, request_id: str) -> ExtractedDocument:
        try:
            UUID(request_id)
        except ValueError as error:
            raise DocumentParserFailure("invalid_parser_output", retryable=False) from error
        self.request_path.mkdir(parents=True, exist_ok=True)
        self.result_path.mkdir(parents=True, exist_ok=True)
        request = self.request_path / f"{request_id}.json"
        result = self.result_path / f"{request_id}.json"
        temporary = request.with_suffix(".tmp")
        payload = {
            "request_id": request_id,
            "storage_id": storage_id,
            "media_type": media_type,
            **self.configuration,
        }
        encoded = json.dumps(payload, separators=(",", ":")).encode()
        try:
            temporary.write_bytes(encoded)
            os.replace(temporary, request)
            deadline = time.monotonic() + self.timeout_seconds + 2
            while time.monotonic() < deadline:
                if result.is_file():
                    return self._read_result(result)
                time.sleep(0.05)
            raise DocumentParserFailure("parser_timeout", retryable=True)
        except DocumentParserFailure:
            raise
        except OSError as error:
            raise DocumentParserFailure("parser_unavailable", retryable=True) from error
        finally:
            temporary.unlink(missing_ok=True)
            request.unlink(missing_ok=True)
            result.unlink(missing_ok=True)

    def _read_result(self, path: Path) -> ExtractedDocument:
        try:
            raw = path.read_bytes()
            if len(raw) > self.max_output_bytes:
                raise ValueError("oversized result")
            payload = json.loads(raw)
            if payload.get("ok") is not True:
                code = payload.get("code")
                safe = code if code in _SAFE_CODES else "invalid_parser_output"
                retryable = safe in {"parser_timeout", "parser_unavailable"}
                raise DocumentParserFailure(safe, retryable=retryable)
            kind = payload["kind"]
            if kind == "pdf":
                pages = tuple(
                    ExtractedPage(number=int(page["number"]), text=str(page["text"]))
                    for page in payload["pages"]
                )
                text = None
            elif kind == "docx":
                pages = ()
                text = str(payload["text"])
            else:
                raise ValueError("unknown kind")
            return ExtractedDocument(
                kind=kind,
                pages=pages,
                text=text,
                warnings=tuple(str(item) for item in payload.get("warnings", [])),
            )
        except DocumentParserFailure:
            raise
        except (OSError, TypeError, ValueError, KeyError, json.JSONDecodeError) as error:
            raise DocumentParserFailure("invalid_parser_output", retryable=False) from error


__all__ = ["SandboxedDocumentParser"]
