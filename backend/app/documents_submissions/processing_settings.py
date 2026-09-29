"""Validated limits for hostile document processing and user retries."""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from app.system.settings import ConfigurationError


@dataclass(frozen=True, slots=True)
class ProcessingSettings:
    max_pages: int = 500
    max_text_characters: int = 5_000_000
    max_output_bytes: int = 16 * 1024 * 1024
    timeout_seconds: float = 60.0
    chunk_characters: int = 1200
    automatic_attempts: int = 3
    user_retry_limit: int = 3
    retry_cooldown_seconds: int = 300
    request_path: str = "/var/lib/researchmap/parser-requests"
    result_path: str = "/var/lib/researchmap/parser-results"

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "ProcessingSettings":
        values = os.environ if environ is None else environ
        errors: list[str] = []

        def integer(name: str, default: int, minimum: int, maximum: int) -> int:
            raw = values.get(name, str(default)).strip()
            try:
                parsed = int(raw)
            except ValueError:
                errors.append(f"{name} must be a whole number")
                return default
            if not minimum <= parsed <= maximum:
                errors.append(f"{name} must be between {minimum} and {maximum}")
            return parsed

        def decimal(name: str, default: float, minimum: float, maximum: float) -> float:
            raw = values.get(name, str(default)).strip()
            try:
                parsed = float(raw)
            except ValueError:
                errors.append(f"{name} must be a number")
                return default
            if not minimum <= parsed <= maximum:
                errors.append(f"{name} must be between {minimum:g} and {maximum:g}")
            return parsed

        settings = cls(
            max_pages=integer("DOCUMENT_PROCESSING_MAX_PAGES", 500, 1, 5000),
            max_text_characters=integer(
                "DOCUMENT_PROCESSING_MAX_TEXT_CHARACTERS", 5_000_000, 1_000, 50_000_000
            ),
            max_output_bytes=integer(
                "DOCUMENT_PROCESSING_MAX_OUTPUT_BYTES",
                16 * 1024 * 1024,
                64 * 1024,
                128 * 1024 * 1024,
            ),
            timeout_seconds=decimal("DOCUMENT_PROCESSING_TIMEOUT_SECONDS", 60, 1, 600),
            chunk_characters=integer("DOCUMENT_CHUNK_CHARACTERS", 1200, 200, 5000),
            automatic_attempts=integer("DOCUMENT_PROCESSING_AUTOMATIC_ATTEMPTS", 3, 1, 10),
            user_retry_limit=integer("DOCUMENT_PROCESSING_USER_RETRY_LIMIT", 3, 0, 20),
            retry_cooldown_seconds=integer(
                "DOCUMENT_PROCESSING_RETRY_COOLDOWN_SECONDS", 300, 0, 86_400
            ),
            request_path=values.get(
                "DOCUMENT_PARSER_REQUEST_PATH", "/var/lib/researchmap/parser-requests"
            ).strip(),
            result_path=values.get(
                "DOCUMENT_PARSER_RESULT_PATH", "/var/lib/researchmap/parser-results"
            ).strip(),
        )

        def absolute(value: str) -> bool:
            return PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute()

        if not absolute(settings.request_path):
            errors.append("DOCUMENT_PARSER_REQUEST_PATH must be absolute")
        if not absolute(settings.result_path):
            errors.append("DOCUMENT_PARSER_RESULT_PATH must be absolute")
        if settings.request_path == settings.result_path:
            errors.append("document parser request and result paths must differ")
        if errors:
            raise ConfigurationError(
                "Invalid document processing configuration:\n"
                + "\n".join(f"- {error}" for error in errors)
            )
        return settings


__all__ = ["ProcessingSettings"]
