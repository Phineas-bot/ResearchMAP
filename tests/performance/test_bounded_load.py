from __future__ import annotations

import json
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from tests.performance.bounded_load import (
    HttpFetcher,
    Observation,
    percentile,
    reject_output_alias,
    run_probe,
    summarize,
)

CONFIGURATION = Path(__file__).with_name("thresholds.json")


def load_configuration() -> dict:
    return json.loads(CONFIGURATION.read_text(encoding="utf-8"))


class BoundedLoadTests(unittest.TestCase):
    def test_nearest_rank_percentile_is_deterministic(self) -> None:
        self.assertEqual(percentile([5, 1, 4, 2, 3], 0.95), 5)
        self.assertEqual(percentile(list(range(1, 101)), 0.95), 95)

    def test_approved_profile_exercises_all_production_read_paths(self) -> None:
        configuration = load_configuration()
        self.assertEqual(configuration["concurrency"], 10)
        self.assertEqual(configuration["measured_requests"], 200)
        self.assertEqual(configuration["p95_ms_max"], 1000)
        self.assertEqual(configuration["request_ms_exclusive_max"], 3000)
        self.assertEqual(
            {target["name"] for target in configuration["targets"]},
            {"readiness", "workspace", "search", "public"},
        )
        self.assertTrue(any(target["authenticated"] for target in configuration["targets"]))
        self.assertTrue(any(not target["authenticated"] for target in configuration["targets"]))

    def test_probe_warms_each_target_and_runs_the_bounded_request_count(self) -> None:
        configuration = load_configuration()
        called: list[str] = []

        def fetch(target: dict) -> Observation:
            called.append(target["name"])
            return Observation(target["name"], target["expected_status"], 25)

        report = run_probe(fetch, configuration)
        self.assertTrue(report["passed"])
        self.assertEqual(report["request_count"], 200)
        self.assertEqual(len(called), 204)
        self.assertEqual(set(called[:4]), {"readiness", "workspace", "search", "public"})

    def test_status_and_latency_regressions_fail_the_gate(self) -> None:
        configuration = load_configuration()
        observations = [
            Observation("readiness", 503, 3100),
            *[Observation("workspace", 200, 1100) for _ in range(199)],
        ]
        report = summarize(observations, configuration)
        self.assertFalse(report["passed"])
        self.assertEqual(report["server_errors"], 1)
        self.assertFalse(report["gates"]["p95_latency"])
        self.assertFalse(report["gates"]["maximum_latency"])

    def test_report_cannot_replace_its_configuration(self) -> None:
        with self.assertRaises(ValueError):
            reject_output_alias(CONFIGURATION, [CONFIGURATION])
        with tempfile.TemporaryDirectory() as directory:
            reject_output_alias(Path(directory) / "report.json", [CONFIGURATION])


class _Api(BaseHTTPRequestHandler):
    """Counts sign-ins and answers a protected path only with the session cookie."""

    sign_ins = 0
    lock = threading.Lock()

    def do_POST(self) -> None:
        self.rfile.read(int(self.headers["Content-Length"]))
        with _Api.lock:
            _Api.sign_ins += 1
        self.send_response(200)
        self.send_header("Set-Cookie", "session=s1; Path=/; HttpOnly")
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        signed_in = "session=s1" in (self.headers.get("Cookie") or "")
        self.send_response(200 if signed_in else 401)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args: object) -> None:
        pass


class HttpFetcherTests(unittest.TestCase):
    def test_threads_share_one_sign_in(self) -> None:
        """Sign-in is setup, not a measured target: concurrent workers must not repeat it.

        Sign-in deliberately runs a slow password hash under a row lock, so ten workers
        signing in at once queue behind each other and the last one can exceed the
        request budget on a busy runner.
        """
        _Api.sign_ins = 0
        server = ThreadingHTTPServer(("127.0.0.1", 0), _Api)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        fetcher = HttpFetcher(
            f"http://127.0.0.1:{server.server_port}", "researcher@researchmap.test", "pw", 5
        )
        target = {"name": "workspace", "path": "/api/v1/proposals", "authenticated": True}

        with ThreadPoolExecutor(max_workers=10) as executor:
            observations = list(executor.map(fetcher, [target] * 40))

        self.assertEqual(_Api.sign_ins, 1)
        self.assertEqual({item.status for item in observations}, {200})


if __name__ == "__main__":
    unittest.main()
