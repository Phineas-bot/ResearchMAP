"""Download the pinned model sources when the images are built (ADR-018).

    python -m app.intelligence.fetch_model /downloads [--seed /seed]

Every source file of every model in ``MODEL_BUILDS`` is fetched at its pinned revision
and must match its pinned SHA-256. Partial files are kept and resumed, so a slow or
interrupted link finishes on the next try; the image build keeps the directory in a
cache mount for that. It uses only the standard library, so it runs before any
dependency is installed. ``build_models`` then turns the sources into runtime files.

``--seed`` names a directory laid out like the downloads (``<model>/<path>``), such as a
developer's copy of already verified files: a seed file with the pinned checksum is
copied instead of downloaded. Every file is verified either way.
"""

import shutil
import sys
import time
import urllib.request
from pathlib import Path

from app.intelligence.model import MODEL_BUILDS, ModelBuild, file_sha256

HUB = "https://huggingface.co"
ATTEMPTS = 40


def _download(url: str, destination: Path) -> None:
    """Download with retries, resuming the partial file left by any earlier attempt."""
    partial = destination.with_suffix(destination.suffix + ".part")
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
                raise
            print(f"retrying {url} after {error}", file=sys.stderr)
            time.sleep(min(5 * attempt, 30))


def fetch(build: ModelBuild, root: Path, seed: Path | None = None) -> Path:
    """The verified sources of one model under ``root``; already verified files stay."""
    target = root / build.directory
    for source in build.sources:
        destination = target / source.path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and file_sha256(destination) == source.sha256:
            continue
        destination.unlink(missing_ok=True)
        seeded = None if seed is None else seed / build.directory / source.path
        if seeded is not None and seeded.is_file() and file_sha256(seeded) == source.sha256:
            shutil.copyfile(seeded, destination)
            continue
        url = f"{HUB}/{build.spec.name}/resolve/{build.spec.revision}/{source.path}"
        _download(url, destination)
        observed = file_sha256(destination)
        if observed != source.sha256:
            destination.unlink()
            raise SystemExit(f"{build.spec.name} {source.path}: checksum mismatch {observed}")
    print(f"{build.spec.name}@{build.spec.revision} sources verified in {target}")
    return target


def main(argv: list[str]) -> int:
    arguments = argv[1:]
    seed: Path | None = None
    if "--seed" in arguments:
        index = arguments.index("--seed")
        seed = Path(arguments[index + 1])
        del arguments[index : index + 2]
    root = Path(arguments[0] if arguments else "/downloads")
    for build in MODEL_BUILDS:
        fetch(build, root, seed)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
