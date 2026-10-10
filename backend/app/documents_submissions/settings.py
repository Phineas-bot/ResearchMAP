"""Upload limits and malware-scanner configuration (RM-031), as approved on issue #23.

Values come from the environment and are validated at startup. The size limit has a hard
ceiling of 200 MiB, and the fake scanner is accepted only in the test environment, so a
production-like deployment always scans with ClamAV and fails closed without it.
"""

import os
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, cast

from app.system.settings import ConfigurationError

MiB = 1024 * 1024
HARD_MAX_BYTES = 200 * MiB
# Kinds a stored version may be. Word versions uploaded before RM-103 stay readable.
FILE_KINDS = ("pdf", "docx")
# New submissions and historical imports accept PDF only (owner decision, 2026-10-08/09).
UPLOAD_KINDS: tuple["FileKind", ...] = ("pdf",)

FileKind = Literal["pdf", "docx"]
ScannerKind = Literal["clamav", "fake"]


@dataclass(frozen=True, slots=True)
class SubmissionSettings:
    max_bytes: int = 50 * MiB
    allowed_kinds: tuple[FileKind, ...] = UPLOAD_KINDS
    # Accepted uploads per person in a rolling hour.
    uploads_per_hour: int = 20
    # Every stored version of a ResearchWork counts, whatever its scan state.
    work_quota_bytes: int = 1024 * MiB
    # Unreferenced stored files younger than this are left for in-flight uploads.
    orphan_retention_hours: int = 24
    scanner: ScannerKind = "clamav"
    clamd_host: str = "scanner"
    clamd_port: int = 3310
    scan_timeout_seconds: float = 120.0

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "SubmissionSettings":
        values = os.environ if environ is None else environ
        environment = values.get("RESEARCHMAP_ENV", "development").strip().lower()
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

        max_bytes = integer("SUBMISSION_MAX_BYTES", 50 * MiB, 1, HARD_MAX_BYTES)
        uploads_per_hour = integer("SUBMISSION_UPLOADS_PER_HOUR", 20, 1, 10_000)
        work_quota_bytes = integer("SUBMISSION_WORK_QUOTA_BYTES", 1024 * MiB, 1, 1024 * 1024 * MiB)
        retention = integer("SUBMISSION_ORPHAN_RETENTION_HOURS", 24, 1, 24 * 365)
        clamd_port = integer("CLAMD_PORT", 3310, 1, 65535)

        # Retired by RM-103: uploads are PDF only. A leftover setting asking for anything
        # else fails loudly rather than being silently ignored.
        legacy = values.get("SUBMISSION_ALLOWED_TYPES", "").strip().lower()
        if legacy and legacy != "pdf":
            errors.append(
                "SUBMISSION_ALLOWED_TYPES is no longer supported: uploads are PDF only. "
                "Remove the setting."
            )
        scanner = values.get("MALWARE_SCANNER", "clamav").strip().lower()
        if scanner not in ("clamav", "fake"):
            errors.append("MALWARE_SCANNER must be clamav or fake")
        elif scanner == "fake" and environment != "test":
            errors.append("MALWARE_SCANNER=fake is allowed only when RESEARCHMAP_ENV is test")
        clamd_host = values.get("CLAMD_HOST", "scanner").strip()
        if scanner == "clamav" and not clamd_host:
            errors.append("CLAMD_HOST must not be empty")
        if work_quota_bytes < max_bytes:
            errors.append("SUBMISSION_WORK_QUOTA_BYTES must be at least SUBMISSION_MAX_BYTES")

        if errors:
            details = "\n".join(f"- {error}" for error in errors)
            raise ConfigurationError(f"Invalid submission configuration:\n{details}")
        return cls(
            max_bytes=max_bytes,
            allowed_kinds=UPLOAD_KINDS,
            uploads_per_hour=uploads_per_hour,
            work_quota_bytes=work_quota_bytes,
            orphan_retention_hours=retention,
            scanner=cast(ScannerKind, scanner),
            clamd_host=clamd_host,
            clamd_port=clamd_port,
        )
