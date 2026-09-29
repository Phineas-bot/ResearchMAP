"""Receiving an upload as a stream (RM-031), as approved on issue #23.

The request body is parsed as it arrives with ``python-multipart``: the ``file`` part goes
straight to an incoming file, hashed and measured, and reading stops as soon as the file
passes the size limit. Nothing is buffered whole in memory or spooled elsewhere. The only
other part accepted is an optional ``sha256`` with the client's own checksum.
"""

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from python_multipart.multipart import MultipartParser, parse_options_header
from starlette.concurrency import run_in_threadpool
from starlette.requests import Request

from app.documents_submissions.storage import IncomingFile, SubmissionFileStore, TooLarge

if TYPE_CHECKING:
    from python_multipart.multipart import MultipartCallbacks

# Room for the multipart boundaries, part headers and the checksum field.
ENVELOPE_BYTES = 64 * 1024
_FIELD_MAX = 128


class UploadMalformed(Exception):
    """The request body is not the expected multipart upload."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(slots=True)
class ReceivedUpload:
    incoming: IncomingFile
    filename: str | None
    declared_type: str | None
    client_sha256: str | None


@dataclass(slots=True)
class _Part:
    headers: dict[bytes, bytes] = field(default_factory=dict[bytes, bytes])
    name: str | None = None
    filename: str | None = None
    content_type: str | None = None
    value: bytearray = field(default_factory=bytearray)


class _Collector:
    """Parser callbacks that route the file part to disk and keep the small field."""

    def __init__(self, store: SubmissionFileStore, limit: int) -> None:
        self._store = store
        self._limit = limit
        self._part = _Part()
        self._field = bytearray()
        self._value = bytearray()
        self.incoming: IncomingFile | None = None
        self.filename: str | None = None
        self.declared_type: str | None = None
        self.checksum: str | None = None
        self.finished = False

    def callbacks(self) -> "MultipartCallbacks":
        return {
            "on_part_begin": self._part_begin,
            "on_header_field": self._header_field,
            "on_header_value": self._header_value,
            "on_header_end": self._header_end,
            "on_headers_finished": self._headers_finished,
            "on_part_data": self._part_data,
            "on_part_end": self._part_end,
            "on_end": self._end,
        }

    def _part_begin(self) -> None:
        self._part = _Part()

    def _header_field(self, data: bytes, start: int, end: int) -> None:
        self._field += data[start:end]

    def _header_value(self, data: bytes, start: int, end: int) -> None:
        self._value += data[start:end]

    def _header_end(self) -> None:
        self._part.headers[bytes(self._field).lower()] = bytes(self._value)
        self._field.clear()
        self._value.clear()

    def _headers_finished(self) -> None:
        disposition, options = parse_options_header(self._part.headers.get(b"content-disposition"))
        if disposition != b"form-data" or b"name" not in options:
            raise UploadMalformed("Each part of the upload needs a form-data name.")
        part = self._part
        part.name = options[b"name"].decode("utf-8", errors="replace")
        if part.name == "file":
            if self.incoming is not None:
                raise UploadMalformed("Upload one file at a time.")
            raw_name = options.get(b"filename")
            part.filename = None if raw_name is None else raw_name.decode("utf-8", "replace")
            content_type = self._part.headers.get(b"content-type")
            part.content_type = (
                None if content_type is None else content_type.decode("latin-1").strip()
            )
            self.incoming = self._store.receive(self._limit)
            self.filename = part.filename
            self.declared_type = part.content_type
        elif part.name != "sha256":
            raise UploadMalformed("Send only the file and, optionally, its sha256 checksum.")

    def _part_data(self, data: bytes, start: int, end: int) -> None:
        if self._part.name == "file":
            assert self.incoming is not None
            self.incoming.write(data[start:end])
            return
        self._part.value += data[start:end]
        if len(self._part.value) > _FIELD_MAX:
            raise UploadMalformed("The sha256 field is too long.")

    def _part_end(self) -> None:
        if self._part.name == "sha256":
            self.checksum = bytes(self._part.value).decode("ascii", errors="replace").strip()

    def _end(self) -> None:
        self.finished = True


async def receive_upload(
    request: Request, store: SubmissionFileStore, limit: int
) -> ReceivedUpload:
    """Stream the body to an incoming file. Raises ``TooLarge`` or ``UploadMalformed``.

    Whatever goes wrong, the incoming file is removed before the error propagates.
    """
    content_type, options = parse_options_header(request.headers.get("content-type"))
    boundary = options.get(b"boundary")
    if content_type != b"multipart/form-data" or not boundary:
        raise UploadMalformed("Send the file as multipart/form-data.")
    collector = _Collector(store, limit)
    try:
        parser = MultipartParser(boundary, collector.callbacks())
        received = 0
        async for chunk in request.stream():
            received += len(chunk)
            if received > limit + ENVELOPE_BYTES:
                raise TooLarge
            await run_in_threadpool(parser.write, chunk)
        parser.finalize()
        if collector.incoming is None or not collector.finished:
            raise UploadMalformed("Choose a file to upload.")
        await run_in_threadpool(collector.incoming.finish)
    except TooLarge:
        _discard(collector)
        raise
    except UploadMalformed:
        _discard(collector)
        raise
    except Exception as error:
        _discard(collector)
        # The parser's own errors mean the body was not a well-formed multipart upload.
        if type(error).__module__.startswith("python_multipart"):
            raise UploadMalformed("The upload could not be read. Try again.") from error
        raise
    return ReceivedUpload(
        incoming=collector.incoming,
        filename=collector.filename,
        declared_type=collector.declared_type,
        client_sha256=collector.checksum,
    )


def _discard(collector: _Collector) -> None:
    if collector.incoming is not None:
        collector.incoming.discard()
