"""What a governed upload must be (RM-031), as approved on issue #23.

New uploads are PDF only (RM-103); the Word (.docx) checks stay for callers that still
allow it. Only PDF and Word (.docx) files are ever accepted. The content decides the type:
the file's signature and structure must agree with its extension and with the type the
browser declared. These are structural checks made before a file is accepted, not a parser: text
extraction happens later, in the worker, on clean files only.

- **PDF:** a ``%PDF-`` header, a ``startxref`` offset inside the file that points at a
  cross-reference table or stream, a document catalogue, and ``%%EOF`` at the end.
  Encrypted documents are rejected.
- **DOCX:** an Office Open XML ZIP package whose content types declare a Word document,
  with its relationships and main part present. Macros, encrypted packages, unsafe or
  duplicate paths, too many entries, extreme compression ratios and oversized
  uncompressed content are rejected. Every entry is decompressed under a hard cap, so the
  declared sizes are never trusted on their own.
"""

import re
import unicodedata
import zipfile
import zlib
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Literal
from xml.etree import ElementTree

from app.documents_submissions.settings import FileKind

PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MEDIA_TYPES: dict[FileKind, str] = {"pdf": PDF_TYPE, "docx": DOCX_TYPE}
EXTENSIONS: dict[str, FileKind] = {".pdf": "pdf", ".docx": "docx"}
# What browsers may declare for each kind; a generic type defers to the content.
DECLARED_TYPES: dict[FileKind, frozenset[str]] = {
    "pdf": frozenset({PDF_TYPE, "application/x-pdf"}),
    "docx": frozenset({DOCX_TYPE}),
}
GENERIC_TYPES = frozenset({"", "application/octet-stream", "binary/octet-stream"})

MAX_ZIP_ENTRIES = 2000
MAX_COMPRESSION_RATIO = 100
RATIO_CHECK_FROM = 64 * 1024
MAX_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
MAX_CONTENT_TYPES_BYTES = 1024 * 1024
FILENAME_MAX = 255

_PDF_HEADER = re.compile(rb"^%PDF-(1\.[0-7]|2\.0)")
_STARTXREF = re.compile(rb"startxref\s+(\d{1,20})\s+%%EOF", re.DOTALL)
_XREF_OBJECT = re.compile(rb"^\s*\d{1,10}\s+\d{1,5}\s+obj\b")
_OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
_ZIP_SIGNATURE = b"PK\x03\x04"
_TAIL = 2048
_SCAN_CHUNK = 1024 * 1024

_CONTENT_TYPES = "{http://schemas.openxmlformats.org/package/2006/content-types}"
_WORD_MAIN = "application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"
_MACRO_MARKERS = ("macroenabled", "vbaproject", "vbadata")


class FileRejected(Exception):
    def __init__(self, status: Literal[415, 422], code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class AcceptedFile:
    kind: FileKind
    media_type: str
    filename: str


def _unsupported(allowed: tuple[FileKind, ...]) -> FileRejected:
    if allowed == ("pdf",):
        return FileRejected(415, "unsupported_file_type", "Upload a PDF file.")
    return FileRejected(415, "unsupported_file_type", "Upload a PDF or Word (.docx) file.")


def _pdf_required() -> FileRejected:
    return FileRejected(
        415,
        "pdf_required",
        "Word documents are no longer accepted. Save your document as a PDF "
        "(in Word: File, Save As, PDF), then upload the PDF.",
    )


def _malformed(kind: FileKind) -> FileRejected:
    name = "PDF" if kind == "pdf" else "Word document"
    return FileRejected(
        422,
        "file_malformed",
        f"This {name} is damaged or incomplete. Export it again and upload the new file.",
    )


def _unsafe() -> FileRejected:
    return FileRejected(
        422,
        "file_unsafe_package",
        "This Word document's package structure isn't allowed. Save it again as a .docx file.",
    )


def display_filename(value: str | None) -> str:
    """The name to show: its last path segment, normalized, without control characters."""
    raw = (value or "").replace("\\", "/").split("/")[-1]
    cleaned = "".join(
        character
        for character in unicodedata.normalize("NFC", raw)
        if unicodedata.category(character)[0] != "C"
    ).strip()
    if len(cleaned) > FILENAME_MAX:
        stem, dot, suffix = cleaned.rpartition(".")
        cleaned = (
            f"{stem[: FILENAME_MAX - len(suffix) - 1]}.{suffix}"
            if dot and len(suffix) <= 10
            else cleaned[:FILENAME_MAX]
        )
    return cleaned


def validate_upload(
    path: Path,
    *,
    size: int,
    filename: str | None,
    declared_type: str | None,
    allowed: tuple[FileKind, ...],
) -> AcceptedFile:
    """Accept the received file or raise ``FileRejected`` saying why."""
    shown = display_filename(filename)
    kind = EXTENSIONS.get(PurePosixPath(shown.lower()).suffix)
    if kind == "docx" and "docx" not in allowed:
        raise _pdf_required()
    if kind is None or kind not in allowed:
        raise _unsupported(allowed)
    if size == 0:
        raise FileRejected(422, "file_empty", "This file is empty. Choose the file again.")
    with path.open("rb") as handle:
        head = handle.read(1024)
    detected: FileKind | None = None
    if head.startswith(b"%PDF-"):
        detected = "pdf"
    elif head.startswith(_ZIP_SIGNATURE):
        detected = "docx"
    elif head.startswith(_OLE_SIGNATURE) and kind == "docx":
        # Word wraps password-protected .docx files, and old .doc files, in this format.
        raise FileRejected(
            422,
            "file_encrypted",
            "This Word document is password-protected or in the old .doc format. "
            "Remove the password or save it as .docx, then upload it again.",
        )
    if detected is None:
        raise _unsupported(allowed)
    declared = (declared_type or "").split(";")[0].strip().lower()
    if detected != kind or (declared not in GENERIC_TYPES and declared not in DECLARED_TYPES[kind]):
        raise FileRejected(
            415,
            "file_type_mismatch",
            "The file's contents don't match its name or type. "
            "Check that you chose the right file.",
        )
    if kind == "pdf":
        _check_pdf(path, size, head)
    else:
        _check_docx(path)
    return AcceptedFile(kind=kind, media_type=MEDIA_TYPES[kind], filename=shown)


def _check_pdf(path: Path, size: int, head: bytes) -> None:
    if not _PDF_HEADER.match(head):
        raise _malformed("pdf")
    with path.open("rb") as handle:
        handle.seek(max(0, size - _TAIL))
        tail = handle.read()
        if b"%%EOF" not in tail[-1024:]:
            raise _malformed("pdf")
        found = list(_STARTXREF.finditer(tail))
        if not found:
            raise _malformed("pdf")
        offset = int(found[-1].group(1))
        if not 0 < offset < size:
            raise _malformed("pdf")
        handle.seek(offset)
        at_offset = handle.read(64)
    if not (at_offset.lstrip().startswith(b"xref") or _XREF_OBJECT.match(at_offset)):
        raise _malformed("pdf")
    has_root = False
    for token in _tokens(path, (b"/Encrypt", b"/Root")):
        if token == b"/Encrypt":
            raise FileRejected(
                422,
                "file_encrypted",
                "This PDF is encrypted or password-protected. "
                "Save an unprotected copy and upload that.",
            )
        has_root = True
    if not has_root:
        raise _malformed("pdf")


def _tokens(path: Path, tokens: tuple[bytes, ...]) -> list[bytes]:
    """Which of these tokens occur in the file, read in chunks that overlap."""
    overlap = max(len(token) for token in tokens) - 1
    found: set[bytes] = set()
    previous = b""
    with path.open("rb") as handle:
        while chunk := handle.read(_SCAN_CHUNK):
            window = previous + chunk
            found.update(token for token in tokens if token in window)
            previous = window[-overlap:]
    # The encryption marker first, so it always decides.
    return [token for token in tokens if token in found]


def _check_docx(path: Path) -> None:
    try:
        with zipfile.ZipFile(path) as package:
            entries = package.infolist()
            _check_entries(entries)
            main_part = _main_part(package)
            names = {entry.filename for entry in entries}
            if "_rels/.rels" not in names or main_part not in names:
                raise _malformed("docx")
            _decompress_all(package, entries)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as error:
        raise _malformed("docx") from error


def _check_entries(entries: list[zipfile.ZipInfo]) -> None:
    if not entries or len(entries) > MAX_ZIP_ENTRIES:
        raise _unsafe()
    seen: set[str] = set()
    total = 0
    for entry in entries:
        name = entry.filename
        parts = name.split("/")
        if (
            not name
            or name.startswith("/")
            or "\\" in name
            or "\0" in name
            or ":" in name
            or any(part in ("", ".", "..") for part in parts[:-1])
            or parts[-1] in (".", "..")
        ):
            raise _unsafe()
        folded = name.casefold()
        if folded in seen:
            raise _unsafe()
        seen.add(folded)
        if entry.flag_bits & 0x1:
            raise FileRejected(
                422,
                "file_encrypted",
                "This Word document is encrypted. Remove the password and upload it again.",
            )
        if any(marker in folded for marker in _MACRO_MARKERS):
            raise _macros()
        if entry.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise _malformed("docx")
        if entry.file_size > RATIO_CHECK_FROM and (
            entry.compress_size == 0
            or entry.file_size / entry.compress_size > MAX_COMPRESSION_RATIO
        ):
            raise _unsafe()
        total += entry.file_size
        if total > MAX_UNCOMPRESSED_BYTES:
            raise _unsafe()


def _macros() -> FileRejected:
    return FileRejected(
        422,
        "file_contains_macros",
        "This Word document contains macros. Save it as a macro-free .docx file and upload it.",
    )


def _main_part(package: zipfile.ZipFile) -> str:
    """The Word main document part named by ``[Content_Types].xml``."""
    try:
        info = package.getinfo("[Content_Types].xml")
    except KeyError as error:
        raise _malformed("docx") from error
    if info.file_size > MAX_CONTENT_TYPES_BYTES:
        raise _unsafe()
    with package.open(info) as handle:
        document = handle.read(MAX_CONTENT_TYPES_BYTES + 1)
    if (
        len(document) > MAX_CONTENT_TYPES_BYTES
        or b"<!DOCTYPE" in document
        or b"<!ENTITY" in document
    ):
        raise _unsafe()
    try:
        root = ElementTree.fromstring(document)
    except ElementTree.ParseError as error:
        raise _malformed("docx") from error
    declared = [
        (element.get("PartName", ""), element.get("ContentType", "").strip().lower())
        for element in root.iter(f"{_CONTENT_TYPES}Override")
    ] + [
        ("", element.get("ContentType", "").strip().lower())
        for element in root.iter(f"{_CONTENT_TYPES}Default")
    ]
    if any(marker in content_type for _, content_type in declared for marker in _MACRO_MARKERS):
        raise _macros()
    main = [part for part, content_type in declared if part and content_type == _WORD_MAIN]
    if len(main) != 1:
        # A template, a macro-enabled type or no Word document at all.
        raise _malformed("docx")
    return main[0].lstrip("/")


def _decompress_all(package: zipfile.ZipFile, entries: list[zipfile.ZipInfo]) -> None:
    """Inflate every entry under the caps; the CRC check catches corrupt data."""
    total = 0
    for entry in entries:
        if entry.is_dir():
            continue
        with package.open(entry) as handle:
            while chunk := handle.read(_SCAN_CHUNK):
                total += len(chunk)
                if total > MAX_UNCOMPRESSED_BYTES:
                    raise _unsafe()
