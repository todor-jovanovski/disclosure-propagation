"""Immutable, content-addressed storage for downloaded files, with an index of every fetch."""

import hashlib
import shutil
import sqlite3
import uuid
import zlib
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path


@dataclass(frozen=True)
class RawObject:
    source: str
    key: str
    url: str
    sha256: str
    size: int
    fetched_at: datetime


# zlib's default level: filed HTML shrinks about twelvefold at about 160 MB/s on a laptop.
COMPRESSION_LEVEL = 6
# Content that compresses to more than this share of its size is kept as it came.
COMPRESSED_AT_MOST = 0.9
# Archives (zip, gzip) are compressed already, and steps open them in place.
ARCHIVE_SIGNATURES = (b"PK\x03\x04", b"PK\x05\x06", b"\x1f\x8b")


class RawStore:
    """Files are stored once by their SHA-256; the index records which fetch produced which file.

    Content put whole is kept compressed when that saves space, as filed documents always do,
    under the SHA-256 of what was fetched, so compression changes no address; an archive, and a
    download moved in from a file, stay as they came, so that `path` can open them in place.
    """

    def __init__(self, root: Path) -> None:
        self._root = root
        self._objects = root / "objects"
        self._objects.mkdir(parents=True, exist_ok=True)
        self._index = root / "index.sqlite"
        with self._connect() as db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS fetches ("
                " source TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL,"
                " sha256 TEXT NOT NULL, size INTEGER NOT NULL, fetched_at TEXT NOT NULL)"
            )
            db.execute(
                "CREATE INDEX IF NOT EXISTS fetches_by_key ON fetches (source, key, fetched_at)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS missing ("
                " source TEXT NOT NULL, key TEXT NOT NULL, url TEXT NOT NULL,"
                " status INTEGER NOT NULL, checked_at TEXT NOT NULL, PRIMARY KEY (source, key))"
            )

    def path(self, sha256: str) -> Path:
        """Where an object stored as it came lies, as a download moved in with `put_file` does."""
        return self._objects / sha256[:2] / sha256

    def _compressed_path(self, sha256: str) -> Path:
        return self._objects / sha256[:2] / f"{sha256}.z"

    def staging_path(self, name: str) -> Path:
        """A scratch path on the same file system, for downloads that are moved in afterwards."""
        staging = self._root / "staging"
        staging.mkdir(parents=True, exist_ok=True)
        return staging / name

    def put_bytes(self, *, source: str, key: str, url: str, content: bytes) -> RawObject:
        sha256 = hashlib.sha256(content).hexdigest()
        if not (self.path(sha256).exists() or self._compressed_path(sha256).exists()):
            compressed = (
                None
                if content.startswith(ARCHIVE_SIGNATURES)
                else zlib.compress(content, COMPRESSION_LEVEL)
            )
            if compressed is not None and len(compressed) <= COMPRESSED_AT_MOST * len(content):
                self._write(self._compressed_path(sha256), compressed)
            else:
                self._write(self.path(sha256), content)
        return self._record(source, key, url, sha256, len(content))

    def _write(self, target: Path, data: bytes) -> None:
        target.parent.mkdir(parents=True, exist_ok=True)
        # Writers of the same content, in other threads or processes, each use their own.
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        temporary.write_bytes(data)
        temporary.replace(target)

    def put_file(
        self, *, source: str, key: str, url: str, file: Path, sha256: str, size: int
    ) -> RawObject:
        """Move an already hashed file into the store."""
        target = self.path(sha256)
        if target.exists():
            file.unlink()
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(file, target)
        return self._record(source, key, url, sha256, size)

    def latest(self, source: str, key: str) -> RawObject | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT source, key, url, sha256, size, fetched_at FROM fetches"
                " WHERE source = ? AND key = ? ORDER BY fetched_at DESC LIMIT 1",
                (source, key),
            ).fetchone()
        if row is None:
            return None
        return RawObject(row[0], row[1], row[2], row[3], row[4], datetime.fromisoformat(row[5]))

    def read_bytes(self, sha256: str) -> bytes:
        try:
            return zlib.decompress(self._compressed_path(sha256).read_bytes())
        except FileNotFoundError:
            return self.path(sha256).read_bytes()

    def record_missing(self, *, source: str, key: str, url: str, status: int) -> None:
        """Remember that a document does not exist, so no run asks for it again."""
        with self._connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO missing VALUES (?, ?, ?, ?, ?)",
                (source, key, url, status, datetime.now(UTC).isoformat()),
            )

    def is_missing(self, source: str, key: str) -> bool:
        with self._connect() as db:
            row = db.execute(
                "SELECT 1 FROM missing WHERE source = ? AND key = ?", (source, key)
            ).fetchone()
        return row is not None

    def _record(self, source: str, key: str, url: str, sha256: str, size: int) -> RawObject:
        fetched_at = datetime.now(UTC)
        with self._connect() as db:
            db.execute(
                "INSERT INTO fetches VALUES (?, ?, ?, ?, ?, ?)",
                (source, key, url, sha256, size, fetched_at.isoformat()),
            )
        return RawObject(source, key, url, sha256, size, fetched_at)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self._index)
        try:
            connection.execute("PRAGMA journal_mode=WAL")
            with connection:
                yield connection
        finally:
            connection.close()
