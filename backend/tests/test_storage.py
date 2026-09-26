import hashlib
import re
from pathlib import Path

import pytest

from app.system.storage import LocalObjectStorage, StorageKeyError


def test_stored_content_gets_a_generated_key_and_verifiable_checksum(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    content = b"diagnostic document"

    stored = storage.put(content)

    assert re.fullmatch(r"objects/[0-9a-f]{2}/[0-9a-f]{32}", stored.key)
    assert stored.sha256 == hashlib.sha256(content).hexdigest()
    assert stored.size_bytes == len(content)
    assert storage.checksum(stored.key) == stored.sha256
    assert (tmp_path / stored.key).read_bytes() == content
    assert not list(tmp_path.rglob(".incoming-*"))


def test_identical_content_never_reuses_a_key(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)

    assert storage.put(b"same").key != storage.put(b"same").key


@pytest.mark.parametrize(
    "key",
    [
        "../outside",
        "objects/../../etc/passwd",
        "/etc/passwd",
        "objects/ab/thesis.pdf",
        "objects/AB/0123456789abcdef0123456789abcdef",
    ],
)
def test_keys_not_generated_by_storage_are_rejected(tmp_path: Path, key: str) -> None:
    storage = LocalObjectStorage(tmp_path)

    with pytest.raises(StorageKeyError):
        storage.checksum(key)
    with pytest.raises(StorageKeyError):
        storage.delete(key)


def test_tampered_content_changes_the_observed_checksum(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    stored = storage.put(b"original")

    (tmp_path / stored.key).write_bytes(b"tampered")

    assert storage.checksum(stored.key) != stored.sha256


def test_purge_removes_only_managed_objects(tmp_path: Path) -> None:
    storage = LocalObjectStorage(tmp_path)
    storage.put(b"one")
    storage.put(b"two")
    unmanaged = tmp_path / "keep.txt"
    unmanaged.write_text("not managed")

    assert storage.purge() == 2
    assert unmanaged.exists()
