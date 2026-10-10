"""Load a faculty's compliance standards from a definition file, through the API (RM-108).

The faculty's dean runs it: it signs in as them, acts in their Faculty Administrator role
for the definition's faculty, and for each standard creates a draft, validates it and
activates it from a future time, exactly as the Standards page would. Every step is the
API's own, so each is authorised and audited as the dean.

It is safe to run again: a standard whose latest version already has the same rules and is
activated is left alone. A changed definition starts the next version of that standard.

    python tools/load_standards.py docs/standards/it-faculty-final-submissions.json \
        --base-url http://localhost:3400 --email dean.it@example.edu

The password is read from RESEARCHMAP_STANDARDS_PASSWORD, or asked for.
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any
from urllib.error import HTTPError
from urllib.request import HTTPCookieProcessor, Request, build_opener

API = "/api/v1"
# A request: (method, path, JSON body or None, headers) -> (status, decoded JSON body).
Transport = Callable[[str, str, Any, dict[str, str]], tuple[int, Any]]


class LoadError(Exception):
    pass


def http_transport(base_url: str, *, timeout: float = 30) -> Transport:
    """Talk to a running ResearchMAP over HTTP, keeping the session cookie."""
    opener = build_opener(HTTPCookieProcessor(CookieJar()))

    def send(method: str, path: str, body: Any, headers: dict[str, str]) -> tuple[int, Any]:
        data = None if body is None else json.dumps(body).encode()
        request = Request(
            base_url.rstrip("/") + path,
            data=data,
            method=method,
            headers={"Content-Type": "application/json", **headers},
        )
        try:
            with opener.open(request, timeout=timeout) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except HTTPError as error:
            raw = error.read()
            return error.code, json.loads(raw) if raw else None

    return send


@dataclass
class Session:
    transport: Transport
    csrf_token: str = ""

    def call(self, method: str, path: str, body: Any = None) -> Any:
        headers = (
            {} if method == "GET" or not self.csrf_token else {"X-CSRF-Token": self.csrf_token}
        )
        status, data = self.transport(method, API + path, body, headers)
        if status >= 400:
            error = (data or {}).get("error", {}) if isinstance(data, dict) else {}
            raise LoadError(
                f"{method} {path} failed with {status}: "
                f"{error.get('code', 'error')}: {error.get('message', '')}".rstrip(": ")
            )
        return data


@dataclass
class Report:
    lines: list[str] = field(default_factory=list)

    def add(self, line: str) -> None:
        self.lines.append(line)


def sign_in_as_dean(session: Session, email: str, password: str, faculty_code: str) -> None:
    me = session.call("POST", "/auth/sign-in", {"email": email, "password": password})
    session.csrf_token = me["csrf_token"]
    role = next(
        (
            item
            for item in me["roles"]
            if item["role_code"] == "faculty_administrator"
            and ((item.get("scope") or {}).get("faculty") or {}).get("code") == faculty_code
        ),
        None,
    )
    if role is None:
        raise LoadError(f"{email} is not a Faculty Administrator of {faculty_code}.")
    switched = session.call("PUT", "/me/active-role", {"assignment_id": role["assignment_id"]})
    session.csrf_token = switched.get("csrf_token", session.csrf_token)


def _faculty_id(session: Session, code: str) -> str:
    faculties = session.call("GET", "/faculties?page_size=100")["items"]
    found = next((item["id"] for item in faculties if item["code"] == code), None)
    if found is None:
        raise LoadError(f"There is no faculty with code {code}.")
    return found


def _latest(versions: list[dict[str, Any]], standard: dict[str, Any]) -> dict[str, Any] | None:
    scoped = [
        item
        for item in versions
        if item["scope"]["research_type"] == standard["research_type"]
        and item["scope"]["submission_requirement_code"] == standard["submission_requirement_code"]
    ]
    return max(scoped, key=lambda item: item["version"], default=None)


def load(
    session: Session,
    definition: dict[str, Any],
    *,
    effective_at: datetime,
    report: Report,
) -> None:
    faculty_id = _faculty_id(session, definition["faculty_code"])
    existing = session.call("GET", f"/standard-profiles?faculty_id={faculty_id}")["items"]
    for standard in definition["standards"]:
        scope = f"{standard['research_type']} {standard['submission_requirement_code']}"
        latest = _latest(existing, standard)
        if latest is not None and latest["rules"] == standard["rules"]:
            if latest["status"] == "VALIDATED" and latest["activation"] is not None:
                report.add(f"{scope}: version {latest['version']} already in force; unchanged.")
                continue
            version = latest
        elif latest is not None and latest["status"] == "DRAFT":
            version = session.call(
                "PATCH", f"/standard-versions/{latest['id']}", {"rules": standard["rules"]}
            )
        elif latest is not None:
            draft = session.call("POST", f"/standard-profiles/{latest['profile_id']}/versions")
            version = session.call(
                "PATCH", f"/standard-versions/{draft['id']}", {"rules": standard["rules"]}
            )
        else:
            version = session.call(
                "POST",
                "/standard-profiles",
                {
                    "faculty_id": faculty_id,
                    "research_type": standard["research_type"],
                    "submission_requirement_code": standard["submission_requirement_code"],
                    "rules_schema_version": 1,
                    "rules": standard["rules"],
                },
            )
        if version["status"] == "DRAFT":
            version = session.call("POST", f"/standard-versions/{version['id']}/validate")
        if version.get("activation") is None:
            session.call(
                "POST",
                f"/standard-versions/{version['id']}/activations",
                {"effective_at": effective_at.isoformat(), "rationale": definition["rationale"]},
            )
        report.add(
            f"{scope}: version {version['version']} validated and activated from "
            f"{effective_at.isoformat()}."
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("definition", type=Path)
    parser.add_argument("--base-url", default="http://localhost:3400")
    parser.add_argument("--email", required=True, help="The faculty's dean")
    parser.add_argument(
        "--starts-in-minutes",
        type=int,
        default=5,
        help="Activation must be in the future; the default is five minutes from now.",
    )
    args = parser.parse_args(argv)
    definition = json.loads(args.definition.read_text(encoding="utf-8"))
    password = os.environ.get("RESEARCHMAP_STANDARDS_PASSWORD") or getpass.getpass("Password: ")
    session = Session(http_transport(args.base_url))
    report = Report()
    try:
        sign_in_as_dean(session, args.email, password, definition["faculty_code"])
        load(
            session,
            definition,
            effective_at=datetime.now(UTC) + timedelta(minutes=max(1, args.starts_in_minutes)),
            report=report,
        )
    except LoadError as error:
        print("\n".join([*report.lines, f"Stopped: {error}"]), file=sys.stderr)
        return 1
    print("\n".join(report.lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
