"""A small HTTP client for ResearchMAP's API, using only the standard library.

The seed and the journeys act exactly as people do: they sign in, keep the session
cookie, send the CSRF token and an idempotency key on writes, and read the same JSON
the workspace reads. Nothing here touches the database.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from http.cookiejar import CookieJar
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, OpenerDirector, Request, build_opener

API = "/api/v1"


class JourneyError(AssertionError):
    """A request answered differently from what the journey requires."""


@dataclass(frozen=True)
class Reply:
    status: int
    body: bytes
    headers: dict[str, str]

    def json(self) -> Any:
        return json.loads(self.body) if self.body else None


def _lowered(items: Any) -> dict[str, str]:
    return {str(key).lower(): str(value) for key, value in items}


def _send(opener: OpenerDirector, request: Request, timeout: float) -> Reply:
    try:
        with opener.open(request, timeout=timeout) as response:
            return Reply(response.status, response.read(), _lowered(response.headers.items()))
    except HTTPError as error:
        return Reply(error.code, error.read(), _lowered(error.headers.items()))


def wait[T](what: str, probe: Callable[[], T | None], timeout: float = 300) -> T:
    """Poll until ``probe`` returns something truthy; fail after ``timeout`` seconds."""
    deadline = time.monotonic() + timeout
    while True:
        value = probe()
        if value:
            return value
        if time.monotonic() > deadline:
            raise JourneyError(f"timed out after {timeout:.0f} s waiting for {what}")
        time.sleep(2)


class Anonymous:
    """A visitor with no session, as the public portal sees them."""

    def __init__(self, base: str, timeout: float = 120) -> None:
        self.base = base.rstrip("/")
        self.timeout = timeout
        self.opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def request(
        self,
        method: str,
        path: str,
        *,
        body: Any = None,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
    ) -> Reply:
        url = self.base + API + path
        if params:
            url += "?" + urlencode(
                [(key, item) for key, value in params.items() for item in _listed(value)]
            )
        sent = dict(headers or {})
        if body is not None:
            data = json.dumps(body).encode()
            sent["Content-Type"] = "application/json"
        return _send(
            self.opener, Request(url, data=data, method=method, headers=sent), self.timeout
        )

    def expect(self, reply: Reply, *statuses: int, what: str) -> Any:
        if reply.status not in statuses:
            raise JourneyError(
                f"{what}: expected {'/'.join(map(str, statuses))}, got {reply.status}: "
                f"{reply.body[:400].decode('utf-8', 'replace')}"
            )
        return (
            reply.json()
            if reply.headers.get("content-type", "").startswith("application/json")
            else reply.body
        )

    def get(self, path: str, *statuses: int, what: str | None = None, **params: Any) -> Any:
        return self.expect(
            self.request("GET", path, params=params), *(statuses or (200,)), what=what or path
        )

    def status(self, path: str, **params: Any) -> int:
        return self.request("GET", path, params=params).status


def _listed(value: Any) -> list[Any]:
    return list(value) if isinstance(value, (list, tuple)) else [value]


class Session(Anonymous):
    """A signed-in person acting in one role."""

    def __init__(
        self,
        base: str,
        email: str,
        password: str,
        role: str | None = None,
        timeout: float = 120,
    ) -> None:
        super().__init__(base, timeout)
        self.email = email
        self.me = self.expect(
            self.request("POST", "/auth/sign-in", body={"email": email, "password": password}),
            200,
            what=f"sign in as {email}",
        )
        if role is not None:
            self.act_as(role)

    @property
    def user_id(self) -> str:
        return str(self.me["user"]["id"])

    def act_as(self, role: str) -> None:
        if (self.me.get("active_role") or {}).get("role_code") == role:
            return
        assignment = next(
            (item["assignment_id"] for item in self.me["roles"] if item["role_code"] == role),
            None,
        )
        if assignment is None:
            raise JourneyError(f"{self.email} has no {role} role")
        self.me = self.expect(
            self.request(
                "PUT",
                "/me/active-role",
                body={"assignment_id": assignment},
                headers=self._headers(),
            ),
            200,
            what=f"{self.email} acts as {role}",
        )

    def _headers(self, key: str | None = None) -> dict[str, str]:
        headers = {"X-CSRF-Token": self.me["csrf_token"]}
        if key is not None:
            headers["Idempotency-Key"] = key
        return headers

    def write(
        self,
        method: str,
        path: str,
        body: Any = None,
        *,
        key: str | None = None,
    ) -> Reply:
        return self.request(method, path, body=body, headers=self._headers(key or uuid.uuid4().hex))

    def post(
        self,
        path: str,
        body: Any = None,
        *statuses: int,
        key: str | None = None,
        what: str | None = None,
    ) -> Any:
        return self.expect(
            self.write("POST", path, body, key=key),
            *(statuses or (200, 201)),
            what=what or f"POST {path} as {self.email}",
        )

    def put(self, path: str, body: Any, *statuses: int, what: str | None = None) -> Any:
        return self.expect(
            self.write("PUT", path, body),
            *(statuses or (200,)),
            what=what or f"PUT {path} as {self.email}",
        )

    def upload(
        self,
        path: str,
        filename: str,
        content: bytes,
        *statuses: int,
        key: str | None = None,
        what: str | None = None,
    ) -> Any:
        boundary = uuid.uuid4().hex
        data = (
            (
                f'--{boundary}\r\nContent-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\nContent-Type: application/pdf\r\n\r\n'
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        headers = self._headers(key or uuid.uuid4().hex)
        headers["Content-Type"] = f"multipart/form-data; boundary={boundary}"
        return self.expect(
            self.request("POST", path, data=data, headers=headers),
            *(statuses or (200, 201)),
            what=what or f"upload {filename} as {self.email}",
        )


def pdf_bytes(lines: list[str]) -> bytes:
    """A one-page PDF holding these lines, small and fully deterministic."""

    def escaped(value: str) -> str:
        return value.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")

    wrapped: list[str] = []
    for line in lines:
        while len(line) > 90:
            cut = line.rfind(" ", 0, 90)
            cut = cut if cut > 0 else 90
            wrapped.append(line[:cut])
            line = line[cut:].lstrip()
        wrapped.append(line)
    stream = (
        "BT /F1 11 Tf 72 740 Td 14 TL "
        + " ".join(f"({escaped(line)}) '" for line in wrapped[:48])
        + " ET"
    )
    content = stream.encode("cp1252", "replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 "
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >> "
        b">> >> /Contents 4 0 R >>",
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for number, item in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + item + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    out += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)
