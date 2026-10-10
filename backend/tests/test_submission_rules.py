"""Upload settings, file rules, the ClamAV adapter and the orchestrator boundary (RM-031).

These need no database.
"""

import ast
import socket
import struct
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest
from conftest import BACKEND_ROOT
from submission_support import docx_bytes, pdf_bytes

from app.documents_submissions.settings import HARD_MAX_BYTES, MiB, SubmissionSettings
from app.documents_submissions.validation import (
    DOCX_TYPE,
    FileRejected,
    display_filename,
    validate_upload,
)
from app.integrations.public import EICAR, ClamdScanner, ScannerUnavailable
from app.system.settings import ConfigurationError


def test_settings_default_to_the_approved_limits() -> None:
    settings = SubmissionSettings.from_environment({})

    assert settings.max_bytes == 50 * MiB
    # RM-103: uploads are PDF only.
    assert settings.allowed_kinds == ("pdf",)
    assert SubmissionSettings.from_environment(
        {"SUBMISSION_ALLOWED_TYPES": "pdf"}
    ).allowed_kinds == ("pdf",)
    assert (settings.scanner, settings.clamd_host, settings.clamd_port) == (
        "clamav",
        "scanner",
        3310,
    )


@pytest.mark.parametrize(
    ("environ", "message"),
    [
        ({"SUBMISSION_MAX_BYTES": str(HARD_MAX_BYTES + 1)}, "SUBMISSION_MAX_BYTES"),
        ({"SUBMISSION_MAX_BYTES": "fifty"}, "SUBMISSION_MAX_BYTES must be a whole number"),
        ({"SUBMISSION_ALLOWED_TYPES": "pdf,exe"}, "SUBMISSION_ALLOWED_TYPES"),
        ({"SUBMISSION_ALLOWED_TYPES": "pdf,docx"}, "uploads are PDF only"),
        ({"SUBMISSION_WORK_QUOTA_BYTES": "1024"}, "at least SUBMISSION_MAX_BYTES"),
        ({"MALWARE_SCANNER": "none"}, "MALWARE_SCANNER must be clamav or fake"),
        ({"MALWARE_SCANNER": "fake"}, "only when RESEARCHMAP_ENV is test"),
        (
            {"MALWARE_SCANNER": "fake", "RESEARCHMAP_ENV": "production"},
            "only when RESEARCHMAP_ENV is test",
        ),
        ({"CLAMD_HOST": " "}, "CLAMD_HOST must not be empty"),
    ],
)
def test_unsafe_settings_are_refused(environ: dict[str, str], message: str) -> None:
    with pytest.raises(ConfigurationError, match=message):
        SubmissionSettings.from_environment(environ)


def test_the_fake_scanner_is_accepted_only_in_tests() -> None:
    settings = SubmissionSettings.from_environment(
        {"MALWARE_SCANNER": "fake", "RESEARCHMAP_ENV": "test", "SUBMISSION_MAX_BYTES": "1048576"}
    )

    assert (settings.scanner, settings.max_bytes) == ("fake", MiB)


def test_display_filenames_lose_paths_and_control_characters() -> None:
    assert display_filename("C:\\Users\\rui\\Draft\x07 report.pdf") == "Draft report.pdf"
    assert display_filename("../../etc/passwd") == "passwd"
    assert display_filename("e\u0301tude.pdf") == "\u00e9tude.pdf"
    long = display_filename("a" * 400 + ".docx")
    assert (len(long), long.endswith(".docx")) == (255, True)


def write(tmp_path: Path, content: bytes) -> Path:
    path = tmp_path / "upload"
    path.write_bytes(content)
    return path


def test_a_pdf_with_a_cross_reference_stream_is_accepted(tmp_path: Path) -> None:
    # startxref points at an indirect object: a cross-reference stream (PDF 1.5 and later).
    content = (
        b"%PDF-1.5\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [] /Count 0 >>\nendobj\n"
    )
    offset = len(content)
    content += (
        b"3 0 obj\n<< /Type /XRef /Size 4 /Root 1 0 R /W [1 2 1] /Length 0 >>\nstream\n"
        b"\nendstream\nendobj\nstartxref\n%d\n%%%%EOF\n" % offset
    )

    accepted = validate_upload(
        write(tmp_path, content),
        size=len(content),
        filename="paper.pdf",
        declared_type="application/octet-stream",
        allowed=("pdf", "docx"),
    )

    assert (accepted.kind, accepted.media_type) == ("pdf", "application/pdf")


def test_a_word_document_is_accepted_and_disallowed_kinds_are_not(tmp_path: Path) -> None:
    content = docx_bytes()
    path = write(tmp_path, content)

    accepted = validate_upload(
        path,
        size=len(content),
        filename="thesis.docx",
        declared_type=DOCX_TYPE,
        allowed=("pdf", "docx"),
    )
    assert accepted.media_type == DOCX_TYPE
    with pytest.raises(FileRejected) as refused:
        validate_upload(
            path, size=len(content), filename="thesis.docx", declared_type=None, allowed=("pdf",)
        )
    # Where only PDF is accepted (RM-103), a Word file is told how to fix it.
    assert (refused.value.status, refused.value.code) == (415, "pdf_required")
    assert "Save your document as a PDF" in refused.value.message


def test_a_startxref_offset_outside_the_file_is_malformed(tmp_path: Path) -> None:
    content = pdf_bytes().replace(b"startxref\n", b"startxref\n9")

    with pytest.raises(FileRejected) as refused:
        validate_upload(
            write(tmp_path, content),
            size=len(content),
            filename="r.pdf",
            declared_type="application/pdf",
            allowed=("pdf",),
        )

    assert refused.value.code == "file_malformed"


@pytest.fixture
def clamd() -> Iterator[tuple[int, list[bytes]]]:
    """A minimal clamd speaking VERSION and INSTREAM on a local port."""
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.bind(("127.0.0.1", 0))
    server.listen()
    streams: list[bytes] = []
    stop = threading.Event()

    def exact(connection: socket.socket, size: int) -> bytes:
        data = b""
        while len(data) < size:
            chunk = connection.recv(size - len(data))
            if not chunk:
                raise ConnectionError
            data += chunk
        return data

    def serve() -> None:
        server.settimeout(0.2)
        while not stop.is_set():
            try:
                connection, _ = server.accept()
            except TimeoutError:
                continue
            with connection:
                command = b""
                while not command.endswith(b"\0"):
                    command += connection.recv(1)
                if command == b"zVERSION\0":
                    connection.sendall(b"ClamAV 1.4.3/27000/Tue Sep 29 2026\0")
                    continue
                received = b""
                while length := struct.unpack("!L", exact(connection, 4))[0]:
                    received += exact(connection, length)
                streams.append(received)
                reply = b"stream: Eicar-Signature FOUND\0" if EICAR in received else b"stream: OK\0"
                connection.sendall(reply)

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    yield server.getsockname()[1], streams
    stop.set()
    thread.join()
    server.close()


def test_the_clamd_adapter_streams_the_file_and_reads_the_verdict(
    tmp_path: Path, clamd: tuple[int, list[bytes]]
) -> None:
    port, streams = clamd
    scanner = ClamdScanner("127.0.0.1", port, timeout_seconds=5)
    big = write(tmp_path, pdf_bytes("clean", filler=200_000))
    infected = tmp_path / "infected"
    infected.write_bytes(b"prefix " + EICAR + b" suffix")

    clean = scanner.scan(big)
    found = scanner.scan(infected)

    assert (clean.outcome, clean.finding) == ("clean", None)
    assert clean.scanner_version == "ClamAV 1.4.3/27000/Tue Sep 29 2026"
    assert (found.outcome, found.finding) == ("infected", "Eicar-Signature")
    assert streams == [big.read_bytes(), infected.read_bytes()]


def test_an_unreachable_clamd_means_no_verdict(tmp_path: Path) -> None:
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    listener.close()

    with pytest.raises(ScannerUnavailable):
        ClamdScanner("127.0.0.1", port, timeout_seconds=1).scan(write(tmp_path, b"%PDF-1.7"))


def test_the_submission_orchestrator_uses_only_public_module_surfaces() -> None:
    """The rule of harness/import-boundaries.toml, applied to the application layer.

    Only the shared runtime (``app.system``) may be imported beyond a public surface.
    """
    surfaces = {"contracts", "events", "public"}
    imported: list[str] = []
    for source in (BACKEND_ROOT / "app/submission_flow").glob("*.py"):
        tree = ast.parse(source.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("app."):
                imported.append(node.module)

    crossing = [name for name in imported if name.split(".")[1] != "system"]
    assert {name.split(".")[1] for name in crossing} == {
        "documents_submissions",
        "identity",
        "research_lifecycle",
    }
    assert [name for name in crossing if name.split(".")[2] not in surfaces] == []
