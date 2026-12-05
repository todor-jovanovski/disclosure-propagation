import hashlib
from pathlib import Path

from disprop.raw import RawStore


def test_identical_content_is_stored_once_and_every_fetch_is_indexed(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    first = store.put_bytes(source="sec", key="a", url="https://x/a", content=b"same")
    second = store.put_bytes(source="sec", key="b", url="https://x/b", content=b"same")
    assert first.sha256 == second.sha256 == hashlib.sha256(b"same").hexdigest()
    assert store.read_bytes(first.sha256) == b"same"
    objects = [path for path in (tmp_path / "objects").rglob("*") if path.is_file()]
    assert len(objects) == 1


def test_latest_returns_the_most_recent_fetch_of_a_key(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    assert store.latest("sec", "a") is None
    store.put_bytes(source="sec", key="a", url="https://x/a", content=b"v1")
    store.put_bytes(source="sec", key="a", url="https://x/a", content=b"v2")
    latest = store.latest("sec", "a")
    assert latest is not None
    assert store.read_bytes(latest.sha256) == b"v2"


def test_put_file_moves_a_hashed_download_into_place(tmp_path: Path) -> None:
    store = RawStore(tmp_path / "raw")
    staging = store.staging_path("download.zip")
    staging.write_bytes(b"archive")
    sha256 = hashlib.sha256(b"archive").hexdigest()
    stored = store.put_file(source="sec", key="z", url="u", file=staging, sha256=sha256, size=7)
    assert not staging.exists()
    assert store.path(stored.sha256).read_bytes() == b"archive"
