"""Download the pinned embedding model when the worker image is built.

    python -m app.intelligence.fetch_model /opt/models/all-MiniLM-L6-v2

Only the files needed to run the model are fetched, at the pinned revision, and the
weights must match the pinned SHA-256. It uses only the standard library, so the image
can fetch the model before installing dependencies and keep it cached when they change.
At run time the worker loads the files offline.
"""

import shutil
import sys
import time
import urllib.request
from pathlib import Path

from app.intelligence.model import (
    BASELINE_MODEL,
    DEFAULT_MODEL_DIR,
    MODEL_FILES,
    WEIGHTS_FILE,
    file_sha256,
)

HUB = "https://huggingface.co"
ATTEMPTS = 12


def _download(url: str, destination: Path) -> None:
    """Download with retries, resuming a partial file so slow links still finish.

    Integrity is not assumed: the caller checks the weights against the pinned SHA-256.
    """
    partial = destination.with_suffix(destination.suffix + ".part")
    partial.unlink(missing_ok=True)
    for attempt in range(1, ATTEMPTS + 1):
        have = partial.stat().st_size if partial.exists() else 0
        request = urllib.request.Request(url, headers={"Range": f"bytes={have}-"} if have else {})
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                resumed = response.status == 206
                total = response.headers.get("Content-Length")
                expected = (have if resumed else 0) + int(total) if total is not None else None
                with partial.open("ab" if resumed else "wb") as out:
                    shutil.copyfileobj(response, out, length=1024 * 1024)
            # A dropped connection can end the stream early without raising.
            size = partial.stat().st_size
            if expected is not None and size != expected:
                raise OSError(f"incomplete download: {size} of {expected} bytes")
            partial.replace(destination)
            return
        except OSError as error:
            if attempt == ATTEMPTS:
                partial.unlink(missing_ok=True)
                raise
            print(f"retrying {url} after {error}", file=sys.stderr)
            time.sleep(min(5 * attempt, 30))


def main(argv: list[str]) -> int:
    target = Path(argv[1] if len(argv) > 1 else DEFAULT_MODEL_DIR)
    for name in MODEL_FILES:
        destination = target / name
        destination.parent.mkdir(parents=True, exist_ok=True)
        url = f"{HUB}/{BASELINE_MODEL.name}/resolve/{BASELINE_MODEL.revision}/{name}"
        _download(url, destination)
    observed = file_sha256(target / WEIGHTS_FILE)
    if observed != BASELINE_MODEL.weights_sha256:
        print(f"model weights checksum mismatch: {observed}", file=sys.stderr)
        return 1
    print(f"{BASELINE_MODEL.name}@{BASELINE_MODEL.revision} verified in {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
