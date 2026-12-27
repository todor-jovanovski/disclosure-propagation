"""Datasets stored as one Parquet file per partition.

Each partition carries the fingerprint of the step run that produced it and a hash of its content.
Digests of a dataset combine content hashes, so downstream steps notice when a recomputed
partition really changed, including downloads whose fingerprint stays the same.

A step that reads only some rows of a shared table names them with `Rows`, as known at its
partition's Knowledge time: its own filing's row, its Source's rows known by then, or a whole table
as known then. Their digest covers only those rows, with ends that lie after the moment read as
open, so facts learnt later leave the partition current; `select` returns the same rows to compute.
"""

import hashlib
import itertools
import re
import threading
import uuid
from collections.abc import Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl

FINGERPRINT_KEY = "disprop.fingerprint"
CONTENT_KEY = "disprop.content"
WRITTEN_AT_KEY = "disprop.written_at"
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._=-]*$")
_HALF = 2**32

type Moment = datetime | date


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


@dataclass(frozen=True)
class Rows:
    """Some rows of a dataset as known at a moment: what one partition reads of a shared table.

    `where` keeps the rows whose columns hold one of the given values. With `known`, the Knowledge
    time column, only rows known by `at` are kept, a null counting as always known, or with `since`
    as well, only rows known from `since` through `at`. `ends`, such as a Valid time's end, read as
    null where they lie after `at`, since an end is learnt only when it comes. `columns` are the
    columns read; the ones named in the selection are always among them. Build one with `of`.
    """

    partitions: tuple[str, ...] | None = None
    where: tuple[tuple[str, tuple[Any, ...]], ...] = ()
    known: str | None = None
    at: Moment | None = None
    since: Moment | None = None
    ends: tuple[str, ...] = ()
    columns: tuple[str, ...] | None = None

    def __post_init__(self) -> None:
        if (self.at is not None or self.since is not None) and self.known is None:
            raise ValueError("a moment needs the Knowledge time column it applies to")

    @classmethod
    def of(
        cls,
        *,
        partitions: Sequence[str] | None = None,
        where: Mapping[str, Any] | None = None,
        known: str | None = None,
        at: Moment | None = None,
        since: Moment | None = None,
        ends: Sequence[str] = (),
        columns: Sequence[str] | None = None,
    ) -> "Rows":
        """A selection; a `where` value may be one value or a list, tuple or set of them."""
        conditions = tuple(
            sorted((column, _values(values)) for column, values in (where or {}).items())
        )
        return cls(
            partitions=None if partitions is None else tuple(partitions),
            where=conditions,
            known=known,
            at=at,
            since=since,
            ends=tuple(ends),
            columns=None if columns is None else tuple(columns),
        )

    @property
    def keyed(self) -> bool:
        """Whether only rows with some key values are read, rather than every key's."""
        return bool(self.where)

    def output(self, available: Sequence[str]) -> list[str]:
        """The columns read: the ones asked for and those the selection filters on."""
        if self.columns is None:
            return list(available)
        named = [column for column, _ in self.where] + [self.known or "", *self.ends]
        return [*self.columns, *(c for c in dict.fromkeys(named) if c and c not in self.columns)]

    def key_values(self) -> Iterator[tuple[Any, ...]]:
        """Every combination of the `where` values, in the order of the `where` columns."""
        return itertools.product(*(values for _, values in self.where))

    def describe(self) -> dict[str, Any]:
        """The selection as JSON values, for fingerprints.

        Without the partitions it reads, since equal rows give equal results whichever partition
        holds them: a filing's own row is the same in every corpus's partition, so what one corpus
        computed for it stays current in another.
        """
        return {
            "where": {column: [_json(value) for value in values] for column, values in self.where},
            "known": self.known,
            "at": _json(self.at),
            "since": _json(self.since),
            "ends": list(self.ends),
            "columns": None if self.columns is None else list(self.columns),
        }


def _values(values: Any) -> tuple[Any, ...]:
    if isinstance(values, list | tuple | set | frozenset):
        return tuple(sorted(values))
    return (values,)


def _json(value: Any) -> Any:
    return value.isoformat() if isinstance(value, date) else value


@dataclass
class _Index:
    """A dataset's rows sorted by key and Knowledge time, with each key's span, for selections."""

    content: str
    frame: pl.DataFrame
    # Each key's rows: their start and stop in `frame`, and how many have no Knowledge time; those
    # come first.
    spans: dict[tuple[Any, ...], tuple[int, int, int]]
    ends: dict[tuple[tuple[Any, ...], str], pl.Series] = field(default_factory=dict)
    sums: dict[tuple[Any, ...], tuple[int, int, int]] = field(default_factory=dict)


class Tables:
    def __init__(self, root: Path) -> None:
        self._root = root
        self._metadata_cache: dict[Path, tuple[tuple[int, int], dict[str, str]]] = {}
        self._indexes: dict[tuple[Any, ...], _Index] = {}
        # Partitions computed at once build each index once between them.
        self._building = threading.Lock()

    @property
    def root(self) -> Path:
        return self._root

    def path(self, dataset: str, partition: str) -> Path:
        directory = self._root / _validate("dataset", dataset)
        return directory / f"{_validate('partition', partition)}.parquet"

    def write(self, dataset: str, partition: str, frame: pl.DataFrame, fingerprint: str) -> None:
        """Replace a partition atomically, so readers never see a partly written file."""
        target = self.path(dataset, partition)
        target.parent.mkdir(parents=True, exist_ok=True)
        # Its own temporary file, so that a concurrent writer of the partition cannot mix into it.
        temporary = target.with_name(f"{target.name}.{uuid.uuid4().hex}.tmp")
        metadata = {
            FINGERPRINT_KEY: fingerprint,
            CONTENT_KEY: content_hash(frame),
            WRITTEN_AT_KEY: datetime.now(UTC).isoformat(),
        }
        try:
            frame.write_parquet(temporary, metadata=metadata)
            temporary.replace(target)
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise
        self._metadata_cache.pop(target, None)

    def fingerprint(self, dataset: str, partition: str) -> str | None:
        return self._metadata(dataset, partition).get(FINGERPRINT_KEY)

    def content(self, dataset: str, partition: str) -> str | None:
        return self._metadata(dataset, partition).get(CONTENT_KEY)

    def written_at(self, dataset: str, partition: str) -> datetime | None:
        """When a partition was last written, or None if it does not exist."""
        written = self._metadata(dataset, partition).get(WRITTEN_AT_KEY)
        return datetime.fromisoformat(written) if written else None

    def partitions(self, dataset: str) -> list[str]:
        directory = self._root / _validate("dataset", dataset)
        if not directory.exists():
            return []
        return sorted(path.stem for path in directory.glob("*.parquet"))

    def exists(self, dataset: str, partition: str) -> bool:
        return self.path(dataset, partition).exists()

    def digest(self, dataset: str, partitions: Iterable[str] | None = None) -> str:
        """Identify the content of a dataset, or of some of its partitions."""
        selected = self.partitions(dataset) if partitions is None else sorted(partitions)
        lines = [f"{partition}:{self.content(dataset, partition)}" for partition in selected]
        return hashlib.sha256("\n".join(lines).encode()).hexdigest()

    def read(
        self,
        dataset: str,
        partitions: Iterable[str] | None = None,
        columns: Sequence[str] | None = None,
    ) -> pl.DataFrame:
        selected = self.partitions(dataset) if partitions is None else list(partitions)
        if not selected:
            raise FileNotFoundError(f"dataset {dataset!r} has no partitions")
        paths = [self.path(dataset, partition) for partition in selected]
        if columns is None:
            return pl.read_parquet(paths)
        return pl.read_parquet(paths, columns=list(columns)).select(columns)

    def select(self, dataset: str, rows: Rows) -> pl.DataFrame:
        """The rows a selection names, with ends after its moment read as null."""
        index = self._index(dataset, rows)
        parts = [
            index.frame.slice(start + low, high - low)
            for _, (start, _, _), low, high in self._spans(index, rows)
        ]
        return _clip(pl.concat(parts) if parts else index.frame.clear(), rows)

    def view_digest(self, dataset: str, rows: Rows) -> str:
        """Identify the content of a selection; equal digests mean `select` returns equal rows.

        Like `content_hash`, it is stable within one Polars version, which is why Polars is pinned.
        """
        index = self._index(dataset, rows)
        count = high_sum = low_sum = 0
        at = rows.at
        for key, (start, stop, _), low, high in self._spans(index, rows):
            ended = (
                ()
                if at is None
                else tuple(self._ended(index, key, start, stop, end, at) for end in rows.ends)
            )
            # The rows read and the ends visible fix the content, so it is hashed once per run.
            memo = (key, low, high, ended)
            if memo not in index.sums:
                index.sums[memo] = _sums(_clip(index.frame.slice(start + low, high - low), rows))
            rows_count, high_part, low_part = index.sums[memo]
            count, high_sum, low_sum = count + rows_count, high_sum + high_part, low_sum + low_part
        identity = f"{index.frame.schema}|{count}|{high_sum}|{low_sum}"
        return hashlib.sha256(identity.encode()).hexdigest()

    def glob(self, dataset: str) -> str:
        """A path pattern for querying every partition from DuckDB."""
        return str(self._root / _validate("dataset", dataset) / "*.parquet")

    def _metadata(self, dataset: str, partition: str) -> dict[str, str]:
        """A partition's metadata, read once while its file stays the same."""
        path = self.path(dataset, partition)
        try:
            status = path.stat()
        except FileNotFoundError:
            return {}
        stamp = (status.st_mtime_ns, status.st_size)
        cached = self._metadata_cache.get(path)
        if cached is not None and cached[0] == stamp:
            return cached[1]
        metadata = pl.read_parquet_metadata(path)
        self._metadata_cache[path] = (stamp, metadata)
        return metadata

    def _index(self, dataset: str, rows: Rows) -> _Index:
        """The dataset sorted for selections of this shape, built once per content."""
        by = [column for column, _ in rows.where]
        shape = (dataset, rows.partitions, tuple(by), rows.known, rows.ends, rows.columns)
        content = self.digest(dataset, rows.partitions)
        index = self._indexes.get(shape)
        if index is not None and index.content == content:
            return index
        with self._building:
            index = self._indexes.get(shape)
            if index is not None and index.content == content:
                return index
            index = self._build_index(dataset, rows, by, content)
            self._indexes[shape] = index
            return index

    def _build_index(self, dataset: str, rows: Rows, by: list[str], content: str) -> _Index:
        frame = self.read(
            dataset, rows.partitions, None if rows.columns is None else rows.output(())
        )
        order = [*by, *([rows.known] if rows.known else [])]
        if order:
            frame = frame.sort(order, nulls_last=False, maintain_order=True)
        nulls = pl.col(rows.known).null_count() if rows.known else pl.lit(0, pl.UInt32)
        if by:
            spans = (
                frame.with_row_index("_row")
                .group_by(by, maintain_order=True)
                .agg(
                    pl.col("_row").min().alias("_start"),
                    (pl.col("_row").max() + 1).alias("_stop"),
                    nulls.alias("_nulls"),
                )
            )
            groups = {
                tuple(row[: len(by)]): (row[-3], row[-2], row[-1]) for row in spans.iter_rows()
            }
        else:
            groups = {(): (0, frame.height, frame.select(nulls).item() if frame.height else 0)}
        return _Index(content, frame, groups)

    def _spans(
        self, index: _Index, rows: Rows
    ) -> Iterator[tuple[tuple[Any, ...], tuple[int, int, int], int, int]]:
        """Each selected key's span, with the part of it known within the selection's moments."""
        for key in rows.key_values():
            span = index.spans.get(key)
            if span is None:
                continue
            start, stop, nulls = span
            size = stop - start
            if rows.known is None:
                yield key, span, 0, size
                continue
            known = index.frame.get_column(rows.known).slice(start + nulls, size - nulls)
            high = size if rows.at is None else nulls + known.search_sorted(rows.at, side="right")
            since = rows.since
            low = 0 if since is None else nulls + known.search_sorted(since, side="left")
            yield key, span, low, max(low, high)

    def _ended(
        self, index: _Index, key: tuple[Any, ...], start: int, stop: int, end: str, at: Moment
    ) -> int:
        """How many of a key's rows have an end by the moment."""
        ends = index.ends.get((key, end))
        if ends is None:
            ends = index.frame.get_column(end).slice(start, stop - start).drop_nulls().sort()
            index.ends[(key, end)] = ends
        return ends.search_sorted(at, side="right")


def _clip(frame: pl.DataFrame, rows: Rows) -> pl.DataFrame:
    if rows.at is None or not rows.ends:
        return frame
    return frame.with_columns(
        pl.when(pl.col(end) <= rows.at).then(pl.col(end)).alias(end) for end in rows.ends
    )


def _sums(frame: pl.DataFrame) -> tuple[int, int, int]:
    """The row count and the sums of the rows' hashes' two halves, exact in 64 bits."""
    hashes = frame.hash_rows(seed=0)
    high = (hashes // _HALF).cast(pl.Int64).sum()
    low = (hashes % _HALF).cast(pl.Int64).sum()
    return frame.height, int(high), int(low)


def content_hash(frame: pl.DataFrame) -> str:
    """Hash a frame's schema and rows in order; stable within one Polars version."""
    digest = hashlib.sha256(str(frame.schema).encode())
    row_hashes = pl.DataFrame({"row": frame.hash_rows(seed=0)})
    digest.update(row_hashes.write_ipc(None).getvalue())
    return digest.hexdigest()
