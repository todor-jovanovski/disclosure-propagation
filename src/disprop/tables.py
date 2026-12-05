"""Datasets stored as one Parquet file per partition.

Each partition carries the fingerprint of the step run that produced it and a hash of its content.
Digests of a dataset combine content hashes, so downstream steps notice when a recomputed
partition really changed, including downloads whose fingerprint stays the same.
"""

import hashlib
import re
from collections.abc import Iterable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import polars as pl

FINGERPRINT_KEY = "disprop.fingerprint"
CONTENT_KEY = "disprop.content"
WRITTEN_AT_KEY = "disprop.written_at"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._=-]*$")


def rows_to_frame(
    rows: Iterable[dict[str, Any]], schema: Mapping[str, pl.DataType], batch_size: int = 100_000
) -> pl.DataFrame:
    """Build a frame from row dictionaries in batches, so millions of rows never sit in Python."""
    frames: list[pl.DataFrame] = []
    batch: list[dict[str, Any]] = []
    for row in rows:
        batch.append(row)
        if len(batch) == batch_size:
            frames.append(pl.DataFrame(batch, schema=dict(schema)))
            batch = []
    if batch or not frames:
        frames.append(pl.DataFrame(batch, schema=dict(schema)))
    return pl.concat(frames)


def _validate(kind: str, name: str) -> str:
    if not _NAME.fullmatch(name):
        raise ValueError(f"invalid {kind} name: {name!r}")
    return name


class Tables:
    def __init__(self, root: Path) -> None:
        self._root = root

    def path(self, dataset: str, partition: str) -> Path:
        directory = self._root / _validate("dataset", dataset)
        return directory / f"{_validate('partition', partition)}.parquet"

    def write(self, dataset: str, partition: str, frame: pl.DataFrame, fingerprint: str) -> None:
        """Replace a partition atomically, so readers never see a partly written file."""
        target = self.path(dataset, partition)
        target.parent.mkdir(parents=True, exist_ok=True)
        temporary = target.with_suffix(".parquet.tmp")
        metadata = {
            FINGERPRINT_KEY: fingerprint,
            CONTENT_KEY: content_hash(frame),
            WRITTEN_AT_KEY: datetime.now(UTC).isoformat(),
        }
        frame.write_parquet(temporary, metadata=metadata)
        temporary.replace(target)

    def fingerprint(self, dataset: str, partition: str) -> str | None:
        return self._metadata(dataset, partition).get(FINGERPRINT_KEY)

    def content(self, dataset: str, partition: str) -> str | None:
        return self._metadata(dataset, partition).get(CONTENT_KEY)

    def partitions(self, dataset: str) -> list[str]:
        directory = self._root / _validate("dataset", dataset)
        if not directory.exists():
            return []
        return sorted(path.stem for path in directory.glob("*.parquet"))

    def digest(self, dataset: str, partitions: Iterable[str] | None = None) -> str:
        """Identify the content of a dataset, or of some of its partitions."""
        selected = self.partitions(dataset) if partitions is None else sorted(partitions)
        lines = [f"{partition}:{self.content(dataset, partition)}" for partition in selected]
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    def read(self, dataset: str, partitions: Iterable[str] | None = None) -> pl.DataFrame:
        selected = self.partitions(dataset) if partitions is None else list(partitions)
        if not selected:
            raise FileNotFoundError(f"dataset {dataset!r} has no partitions")
        return pl.read_parquet([self.path(dataset, partition) for partition in selected])

    def glob(self, dataset: str) -> str:
        """A path pattern for querying every partition from DuckDB."""
        return str(self._root / _validate("dataset", dataset) / "*.parquet")

    def _metadata(self, dataset: str, partition: str) -> dict[str, str]:
        path = self.path(dataset, partition)
        return pl.read_parquet_metadata(path) if path.exists() else {}


def content_hash(frame: pl.DataFrame) -> str:
    """Hash a frame's schema and rows in order; stable within one Polars version."""
    digest = hashlib.sha256(str(frame.schema).encode())
    row_hashes = pl.DataFrame({"row": frame.hash_rows(seed=0)})
    digest.update(row_hashes.write_ipc(None).getvalue())
    return digest.hexdigest()
