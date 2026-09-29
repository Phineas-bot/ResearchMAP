"""One hostile-document extraction child, invoked only by the parser supervisor."""

import json
import sys
import zipfile
from collections.abc import Mapping
from pathlib import Path
from xml.etree import ElementTree

from pypdf import PdfReader
from pypdf.errors import FileNotDecryptedError, PdfReadError

PDF = "application/pdf"
DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_BYTES = 256 * 1024 * 1024


class Refused(Exception):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def _bounded_json(result: Mapping[str, object], maximum: int) -> bytes:
    encoded = json.dumps(result, separators=(",", ":")).encode()
    if len(encoded) > maximum:
        return b'{"ok":false,"code":"invalid_parser_output"}'
    return encoded


def _limited(value: str, consumed: int, maximum: int) -> int:
    total = consumed + len(value)
    if total > maximum:
        raise Refused("text_limit_exceeded")
    return total


def _pdf(path: Path, max_pages: int, max_text: int) -> dict[str, object]:
    try:
        reader = PdfReader(path, strict=True)
        if reader.is_encrypted:
            raise Refused("unsafe_document")
        if len(reader.pages) > max_pages:
            raise Refused("page_limit_exceeded")
        pages: list[dict[str, object]] = []
        consumed = 0
        for number, page in enumerate(reader.pages, start=1):
            value = page.extract_text() or ""
            consumed = _limited(value, consumed, max_text)
            pages.append({"number": number, "text": value})
        return {"ok": True, "kind": "pdf", "pages": pages, "warnings": []}
    except Refused:
        raise
    except (PdfReadError, FileNotDecryptedError, OSError, ValueError) as error:
        raise Refused("unsafe_document") from error


def _docx(path: Path, max_text: int) -> dict[str, object]:
    try:
        with zipfile.ZipFile(path) as package:
            entries = package.infolist()
            if len(entries) > MAX_ZIP_ENTRIES:
                raise Refused("unsafe_document")
            if sum(item.file_size for item in entries) > MAX_ZIP_BYTES:
                raise Refused("unsafe_document")
            if any(
                item.filename.startswith(("/", "\\")) or ".." in Path(item.filename).parts
                for item in entries
            ):
                raise Refused("unsafe_document")
            raw = package.read("word/document.xml")
        root = ElementTree.fromstring(raw)
        namespace = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        paragraphs: list[str] = []
        consumed = 0
        for paragraph in root.iter(f"{namespace}p"):
            value = "".join(node.text or "" for node in paragraph.iter(f"{namespace}t"))
            consumed = _limited(value, consumed, max_text)
            paragraphs.append(value)
        return {"ok": True, "kind": "docx", "text": "\n".join(paragraphs), "warnings": []}
    except Refused:
        raise
    except (OSError, KeyError, ValueError, zipfile.BadZipFile, ElementTree.ParseError) as error:
        raise Refused("unsafe_document") from error


def main() -> int:
    maximum = 1024
    try:
        request = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        maximum = int(request["max_output_bytes"])
        storage_id = str(request["storage_id"])
        if len(storage_id) != 32 or any(
            character not in "0123456789abcdef" for character in storage_id
        ):
            raise Refused("unsafe_document")
        source = Path(sys.argv[2]) / "submissions" / "clean" / storage_id[:2] / storage_id
        media_type = request["media_type"]
        if media_type == PDF:
            result = _pdf(source, int(request["max_pages"]), int(request["max_text_characters"]))
        elif media_type == DOCX:
            result = _docx(source, int(request["max_text_characters"]))
        else:
            raise Refused("unsupported_document")
    except Refused as error:
        result = {"ok": False, "code": error.code}
    except Exception:
        result = {"ok": False, "code": "invalid_parser_output"}
    sys.stdout.buffer.write(_bounded_json(result, maximum))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
