from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

from tests.performance.bounded_load import HttpFetcher, reject_output_alias

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
DEFAULT_SCENARIOS = HERE / "scenarios.json"
TARGETS = {
    "health": {
        "name": "health",
        "path": "/api/v1/system/health",
        "authenticated": False,
        "expected_status": 200,
    },
    "workspace": {
        "name": "workspace",
        "path": "/api/v1/proposals?page=1&page_size=20",
        "authenticated": True,
        "expected_status": 200,
    },
    "search": {
        "name": "search",
        "path": "/api/v1/research-search?q=research",
        "authenticated": True,
        "expected_status": 200,
    },
    "public": {
        "name": "public",
        "path": "/api/v1/public/research?page=1&page_size=20",
        "authenticated": False,
        "expected_status": 200,
    },
}


def compose(action: str, services: list[str]) -> None:
    subprocess.run(
        ["docker", "compose", action, *services],
        cwd=ROOT,
        check=True,
        text=True,
    )


def readiness(base_url: str, expected_status: int, deadline_seconds: float) -> tuple[float, str]:
    started = time.monotonic()
    last_status: int | None = None
    while time.monotonic() - started < deadline_seconds:
        try:
            with urlopen(f"{base_url}/api/v1/system/readiness", timeout=3) as response:
                last_status = response.status
                payload = json.load(response)
        except HTTPError as error:
            last_status = error.code
            payload = json.load(error)
        except (TimeoutError, URLError):
            payload = {}
            if expected_status == 503:
                return time.monotonic() - started, "unavailable"
        if last_status == expected_status:
            expected_payload = "degraded" if expected_status == 503 else "ready"
            if payload.get("status") == expected_payload:
                mode = "degraded" if expected_status == 503 else "ready"
                return time.monotonic() - started, mode
        time.sleep(0.5)
    raise AssertionError(f"readiness did not reach HTTP {expected_status}; last={last_status}")


def exercise_core(
    fetcher: HttpFetcher, target_names: list[str], repeats: int, latency_limit_ms: float
) -> list[dict[str, Any]]:
    observations: list[dict[str, Any]] = []
    for _ in range(repeats):
        for name in target_names:
            observation = fetcher(TARGETS[name])
            if observation.status >= 500:
                raise AssertionError(f"{name} returned HTTP {observation.status}")
            if observation.status != TARGETS[name]["expected_status"]:
                raise AssertionError(f"{name} returned unexpected HTTP {observation.status}")
            if observation.elapsed_ms > latency_limit_ms:
                raise AssertionError(
                    f"{name} took {observation.elapsed_ms:.1f}ms, over {latency_limit_ms:.1f}ms"
                )
            observations.append(
                {
                    "target": name,
                    "status": observation.status,
                    "elapsed_ms": round(observation.elapsed_ms, 3),
                }
            )
    return observations


def run_scenario(
    scenario: dict[str, Any], configuration: dict[str, Any], fetcher: HttpFetcher, base_url: str
) -> dict[str, Any]:
    services = scenario["services"]
    compose("stop", services)
    try:
        detection_seconds = None
        detection_mode = None
        if scenario["readiness_must_degrade"]:
            detection_seconds, detection_mode = readiness(
                base_url, 503, configuration["outage_detection_seconds_max"]
            )
        observations = exercise_core(
            fetcher,
            scenario["core_targets"],
            configuration["core_requests_per_target"],
            configuration["core_request_ms_max"],
        )
    finally:
        compose("start", services)

    recovery_seconds, _ = readiness(base_url, 200, configuration["recovery_seconds_max"])
    return {
        "id": scenario["id"],
        "services": services,
        "detection_seconds": (
            round(detection_seconds, 3) if detection_seconds is not None else None
        ),
        "detection_mode": detection_mode,
        "recovery_seconds": round(recovery_seconds, 3),
        "core_observations": observations,
        "passed": True,
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run controlled RM-092 Compose outages.")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--email", default="researcher@researchmap.test")
    parser.add_argument("--configuration", type=Path, default=DEFAULT_SCENARIOS)
    parser.add_argument("--output", type=Path)
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    reject_output_alias(args.output, [args.configuration])
    configuration = json.loads(args.configuration.read_text(encoding="utf-8"))
    fetcher = HttpFetcher(
        args.base_url,
        args.email,
        os.environ.get("RESEARCHMAP_DEMO_PASSWORD", "researchmap-demo-only"),
        configuration["core_request_ms_max"] / 1000,
    )
    results = [
        run_scenario(scenario, configuration, fetcher, args.base_url)
        for scenario in configuration["live_scenarios"]
    ]
    report = {
        "schema_version": 1,
        "profile": configuration["profile"],
        "recorded_at": datetime.now(UTC).isoformat(),
        "command": shlex.join([sys.executable, *sys.argv]),
        "configuration": configuration,
        "results": results,
        "passed": all(result["passed"] for result in results),
    }
    rendered = json.dumps(report, indent=2, sort_keys=True)
    if args.output:
        args.output.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
