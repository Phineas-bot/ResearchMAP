"""The replaceable file-queue boundary around the hostile document parser."""

# pyright: reportPrivateUsage=false

import json
import threading
import time
from pathlib import Path
from uuid import uuid4

import pytest
from submission_support import docx_bytes, pdf_bytes

from app.documents_submissions.processing_settings import ProcessingSettings
from app.integrations.document_parser_child import (
    Refused,
    _bounded_json,
    _docx,
    _pdf,
)
from app.integrations.documents import DocumentParserFailure
from app.integrations.sandboxed_documents import SandboxedDocumentParser
from app.system.settings import ConfigurationError


def test_processing_limits_and_parser_paths_are_validated() -> None:
    settings = ProcessingSettings.from_environment({})
    assert settings.max_pages == 500
    assert settings.user_retry_limit == 3

    with pytest.raises(ConfigurationError, match="DOCUMENT_PROCESSING_MAX_PAGES"):
        ProcessingSettings.from_environment({"DOCUMENT_PROCESSING_MAX_PAGES": "0"})
    with pytest.raises(ConfigurationError, match="must be absolute"):
        ProcessingSettings.from_environment({"DOCUMENT_PARSER_REQUEST_PATH": "relative"})


def test_docx_child_extracts_unicode_text_under_the_character_limit(tmp_path: Path) -> None:
    source = tmp_path / "source.docx"
    source.write_bytes(docx_bytes("Résumé 🔬"))

    assert _docx(source, 100) == {
        "ok": True,
        "kind": "docx",
        "text": "Résumé 🔬",
        "warnings": [],
    }
    with pytest.raises(Refused, match="text_limit_exceeded"):
        _docx(source, 4)


def test_pdf_child_keeps_pages_separate_and_enforces_page_limit(tmp_path: Path) -> None:
    source = tmp_path / "source.pdf"
    source.write_bytes(pdf_bytes("Traceable PDF"))

    result = _pdf(source, 5, 1000)
    assert result["kind"] == "pdf"
    assert result["pages"] == [{"number": 1, "text": "Traceable PDF"}]
    with pytest.raises(Refused, match="page_limit_exceeded"):
        _pdf(source, 0, 1000)


def test_parser_child_never_writes_more_than_the_output_limit() -> None:
    encoded = _bounded_json({"ok": True, "text": "x" * 200}, 64)

    assert encoded == b'{"ok":false,"code":"invalid_parser_output"}'
    assert len(encoded) <= 64


def test_sandbox_adapter_exchanges_bounded_results_without_source_paths(tmp_path: Path) -> None:
    requests = tmp_path / "requests"
    results = tmp_path / "results"
    request_id = str(uuid4())
    parser = SandboxedDocumentParser(
        requests,
        results,
        timeout_seconds=1,
        max_pages=5,
        max_text_characters=1000,
        max_output_bytes=4096,
    )

    def answer() -> None:
        request_path = requests / f"{request_id}.json"
        while not request_path.exists():
            time.sleep(0.01)
        request = json.loads(request_path.read_text())
        assert request["storage_id"] == "a" * 32
        assert "path" not in request
        results.mkdir(parents=True, exist_ok=True)
        (results / f"{request_id}.json").write_text(
            json.dumps(
                {
                    "ok": True,
                    "kind": "pdf",
                    "pages": [{"number": 1, "text": "Traceable"}],
                    "warnings": [],
                }
            )
        )

    thread = threading.Thread(target=answer)
    thread.start()
    extracted = parser.extract("a" * 32, "application/pdf", request_id)
    thread.join()

    assert extracted.pages[0].text == "Traceable"
    assert list(requests.iterdir()) == []
    assert list(results.iterdir()) == []


def test_sandbox_adapter_allows_only_sanitized_failure_codes(tmp_path: Path) -> None:
    requests = tmp_path / "requests"
    results = tmp_path / "results"
    request_id = str(uuid4())
    parser = SandboxedDocumentParser(
        requests,
        results,
        timeout_seconds=1,
        max_pages=5,
        max_text_characters=1000,
        max_output_bytes=4096,
    )

    def answer() -> None:
        request_path = requests / f"{request_id}.json"
        while not request_path.exists():
            time.sleep(0.01)
        results.mkdir(parents=True, exist_ok=True)
        (results / f"{request_id}.json").write_text(
            json.dumps({"ok": False, "code": "C:\\secret\\source.pdf"})
        )

    thread = threading.Thread(target=answer)
    thread.start()
    with pytest.raises(DocumentParserFailure) as found:
        parser.extract("a" * 32, "application/pdf", request_id)
    thread.join()
    assert found.value.code == "invalid_parser_output"
    assert found.value.retryable is False
