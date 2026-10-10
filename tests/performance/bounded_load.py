from __future__ import annotations

import argparse
import json
import math
import os
import shlex
import statistics
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from http.cookiejar import CookieJar
from pathlib import Path
from typing import Any, Callable
from urllib.error import HTTPError
from urllib.request import Request, build_opener, HTTPCookieProcessor, OpenerDirector

HERE = Path(__file__).resolve().parent
DEFAULT_THRESHOLDS = HERE / "thresholds.json"


@dataclass(frozen=True)
class Observation:
    target: str
    status: int
    elapsed_ms: float


def percentile(values: list[float], percentile_value: float) -> float:
    if not values:
        raise ValueError("at least one value is required")
    ordered = sorted(values)
    index = max(0, math.ceil(percentile_value * len(ordered)) - 1)
    return ordered[index]


def reject_output_alias(output: Path | None, inputs: list[Path]) -> None:
    if output is None:
        return
    resolved_output = output.resolve(strict=False)
    for input_path in inputs:
        resolved_input = input_path.resolve(strict=True)
        same_file = output.exists() and os.path.samefile(output, input_path)
        if resolved_output == resolved_input or same_file:
            raise ValueError(f"output must not replace evaluation input: {input_path}")


def summarize(observations: list[Observation], configuration: dict[str, Any]) -> dict[str, Any]:
    expected = {target["name"]: target["expected_status"] for target in configuration["targets"]}
    durations = [item.elapsed_ms for item in observations]
    unexpected = sum(item.status != expected[item.target] for item in observations)
    server_errors = sum(item.status >= 500 for item in observations)
    p95_ms = percentile(durations, 0.95)
    max_ms = max(durations)
    gates = {
        "request_count": len(observations) == configuration["measured_requests"],
        "unexpected_statuses": unexpected <= configuration["unexpected_statuses_max"],
        "server_errors": server_errors <= configuration["server_errors_max"],
        "p95_latency": p95_ms <= configuration["p95_ms_max"],
        "maximum_latency": max_ms < configuration["request_ms_exclusive_max"],
    }
    return {
        "request_count": len(observations),
        "unexpected_statuses": unexpected,
        "server_errors": server_errors,
        "latency_ms": {
            "median": round(statistics.median(durations), 3),
            "p95": round(p95_ms, 3),
            "maximum": round(max_ms, 3),
        },
        "gates": gates,
        "passed": all(gates.values()),
    }


def run_probe(
    fetch: Callable[[dict[str, Any]], Observation], configuration: dict[str, Any]
) -> dict[str, Any]:
    targets = configuration["targets"]
    for target in targets:
        fetch(target)
    jobs = [targets[index % len(targets)] for index in range(configuration["measured_requests"])]
    with ThreadPoolExecutor(max_workers=configuration["concurrency"]) as executor:
        observations = list(executor.map(fetch, jobs))
    return summarize(observations, configuration)


class HttpFetcher:
    def __init__(self, base_url: str, email: str, password: str, timeout_seconds: float) -> None:
        self.base_url = base_url.rstrip("/")
        self.email = email
        self.password = password
        self.timeout_seconds = timeout_seconds
        self.local = threading.local()
        self._sign_in_lock = threading.Lock()
        self._session: CookieJar | None = None

    def _session_cookies(self) -> CookieJar:
        """Sign in once and share the session with every worker thread.

        Sign-in is setup, not a measured target. It verifies a deliberately slow password
        hash while holding the account's row lock, so workers signing in together queue
        behind each other, and on a busy runner the last one exceeded the request budget.
        The run's warm-up signs in before the measured requests start.
        """
        with self._sign_in_lock:
            if self._session is None:
                cookies = CookieJar()
                self._sign_in(build_opener(HTTPCookieProcessor(cookies)))
                self._session = cookies
            return self._session

    def _sign_in(self, client: OpenerDirector) -> None:
        body = json.dumps({"email": self.email, "password": self.password}).encode()
        request = Request(
            f"{self.base_url}/api/v1/auth/sign-in",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with client.open(request, timeout=self.timeout_seconds) as response:
            if response.status != 200:
                raise RuntimeError(f"sign-in returned HTTP {response.status}")

    def _client(self, authenticated: bool) -> OpenerDirector:
        if not authenticated:
            if not hasattr(self.local, "public_client"):
                self.local.public_client = build_opener()
            return self.local.public_client
        if not hasattr(self.local, "signed_in_client"):
            # CookieJar is thread-safe; each thread keeps its own opener.
            self.local.signed_in_client = build_opener(HTTPCookieProcessor(self._session_cookies()))
        return self.local.signed_in_client

    def __call__(self, target: dict[str, Any]) -> Observation:
        client = self._client(target["authenticated"])
        started = time.perf_counter()
        try:
            with client.open(
                f"{self.base_url}{target['path']}", timeout=self.timeout_seconds
            ) as response:
                status = response.status
                response.read()
        except HTTPError as error:
            status = error.code
            error.read()
        elapsed_ms = (time.perf_counter() - started) * 1000
        return Observation(target=target["name"], status=status, elapsed_ms=elapsed_ms)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the bounded RM-092 HTTP release probe.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="researcher@researchmap.test")
    parser.add_argument("--configuration", type=Path, default=DEFAULT_THRESHOLDS)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    reject_output_alias(args.output, [args.configuration])
    configuration = json.loads(args.configuration.read_text(encoding="utf-8"))
    password = os.environ.get("RESEARCHMAP_DEMO_PASSWORD", "researchmap-demo-only")
    fetcher = HttpFetcher(
        args.base_url,
        args.email,
        password,
        configuration["request_ms_exclusive_max"] / 1000,
    )
    result = run_probe(fetcher, configuration)
    report = {
        "schema_version": 1,
        "profile": configuration["profile"],
        "recorded_at": datetime.now(UTC).isoformat(),
        "command": shlex.join([sys.executable, *sys.argv]),
        "base_url": args.base_url,
        "configuration": configuration,
        "result": result,
    }
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
