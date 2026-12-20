import hashlib
import os
from concurrent.futures import ThreadPoolExecutor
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


def test_writers_of_the_same_content_at_once_all_store_it(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    content = b"the same index page" * 50_000

    def put(n: int) -> str:
        return store.put_bytes(source="sec", key=f"k{n}", url="https://x", content=content).sha256

    with ThreadPoolExecutor(max_workers=8) as pool:
        stored = set(pool.map(put, range(64)))

    assert stored == {hashlib.sha256(content).hexdigest()}
    assert store.read_bytes(stored.pop()) == content


def test_documents_are_kept_compressed_under_the_address_of_their_content(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    page = b"<html><body>" + b"<p>Revenue increased 12 percent.</p>" * 2_000 + b"</body></html>"
    noise = os.urandom(4_096)

    document = store.put_bytes(source="sec", key="page", url="u", content=page)
    noisy = store.put_bytes(source="sec", key="noise", url="u", content=noise)
    archive = store.put_bytes(source="sec", key="zip", url="u", content=b"PK\x03\x04" + page)

    assert document.sha256 == hashlib.sha256(page).hexdigest() and document.size == len(page)
    assert store.read_bytes(document.sha256) == page
    stored = {path.name: path.stat().st_size for path in (tmp_path / "objects").rglob("*")}
    assert stored[f"{document.sha256}.z"] < len(page) / 10
    # What does not compress, and an archive, stay as they came, where `path` finds them.
    assert store.path(noisy.sha256).read_bytes() == noise
    assert store.read_bytes(noisy.sha256) == noise
    assert store.path(archive.sha256).read_bytes().startswith(b"PK")


def test_objects_stored_as_they_came_by_earlier_versions_still_read(tmp_path: Path) -> None:
    store = RawStore(tmp_path)
    content = b"<html>" * 1_000
    sha256 = hashlib.sha256(content).hexdigest()
    store.path(sha256).parent.mkdir(parents=True)
    store.path(sha256).write_bytes(content)

    assert store.read_bytes(sha256) == content
    store.put_bytes(source="sec", key="again", url="u", content=content)
    assert not any(path.suffix == ".z" for path in (tmp_path / "objects").rglob("*"))
