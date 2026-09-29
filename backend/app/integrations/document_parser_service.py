"""No-network supervisor that constrains one parser child per filesystem request."""

import json
import os
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

REQUESTS = Path(os.getenv("DOCUMENT_PARSER_REQUEST_PATH", "/parser/requests"))
RESULTS = Path(os.getenv("DOCUMENT_PARSER_RESULT_PATH", "/parser/results"))
SOURCES = Path(os.getenv("DOCUMENT_STORAGE_PATH", "/documents"))
POLL_SECONDS = 0.1


def _limits(request: dict[str, Any]) -> None:
    memory = 192 * 1024 * 1024
    output = int(request["max_output_bytes"])
    resource.setrlimit(resource.RLIMIT_CPU, (15, 15))
    resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
    resource.setrlimit(resource.RLIMIT_NPROC, (8, 8))
    resource.setrlimit(resource.RLIMIT_NOFILE, (32, 32))
    resource.setrlimit(resource.RLIMIT_FSIZE, (output, output))


def _safe_result(path: Path, payload: dict[str, object], maximum: int) -> None:
    encoded = json.dumps(payload, separators=(",", ":")).encode()
    if len(encoded) > maximum:
        encoded = b'{"ok":false,"code":"invalid_parser_output"}'
    temporary = RESULTS / f".{path.name}.tmp"
    temporary.write_bytes(encoded)
    os.replace(temporary, path)


def process(request_path: Path) -> None:
    result_path = RESULTS / request_path.name
    if result_path.exists():
        return
    try:
        request = json.loads(request_path.read_text(encoding="utf-8"))
        maximum = int(request["max_output_bytes"])
        timeout = float(request.get("timeout_seconds", 60))
        completed = subprocess.run(
            [
                sys.executable,
                "-m",
                "app.integrations.document_parser_child",
                str(request_path),
                str(SOURCES),
            ],
            check=False,
            stdin=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            env={"PATH": os.environ.get("PATH", ""), "PYTHONPATH": "/app"},
            timeout=timeout,
            preexec_fn=lambda: _limits(request),
        )
        if completed.returncode != 0 or len(completed.stdout) > maximum:
            payload: dict[str, object] = {"ok": False, "code": "invalid_parser_output"}
        else:
            payload = json.loads(completed.stdout)
    except subprocess.TimeoutExpired:
        payload = {"ok": False, "code": "parser_timeout"}
        maximum = 1024
    except Exception:
        payload = {"ok": False, "code": "invalid_parser_output"}
        maximum = 1024
    _safe_result(result_path, payload, maximum)


def main() -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    while True:
        for request_path in sorted(REQUESTS.glob("*.json")):
            process(request_path)
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
