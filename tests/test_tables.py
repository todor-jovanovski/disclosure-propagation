from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop.tables import Rows, Tables, rows_to_frame


def test_write_read_and_fingerprint(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    tables.write("prices", "2020", pl.DataFrame({"x": [1, 2]}), fingerprint="f1")
    tables.write("prices", "2021", pl.DataFrame({"x": [3]}), fingerprint="f2")
    assert tables.partitions("prices") == ["2020", "2021"]
    assert tables.fingerprint("prices", "2021") == "f2"
    assert tables.fingerprint("prices", "2022") is None
    assert tables.read("prices").get_column("x").to_list() == [1, 2, 3]
    assert tables.read("prices", ["2021"]).height == 1


def test_digest_follows_content_not_fingerprints(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    tables.write("d", "a", pl.DataFrame({"x": [1]}), fingerprint="1")
    tables.write("d", "b", pl.DataFrame({"x": [1]}), fingerprint="1")
    before, only_a = tables.digest("d"), tables.digest("d", ["a"])
    tables.write("d", "b", pl.DataFrame({"x": [1]}), fingerprint="2")
    assert tables.digest("d") == before
    tables.write("d", "b", pl.DataFrame({"x": [2]}), fingerprint="2")
    assert tables.digest("d") != before
    assert tables.digest("d", ["a"]) == only_a


def test_names_that_could_escape_the_directory_are_rejected(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    with pytest.raises(ValueError, match="partition"):
        tables.path("d", "../x")
    with pytest.raises(ValueError, match="dataset"):
        tables.path("a/b", "p")


def test_reading_an_empty_dataset_fails_loudly(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        Tables(tmp_path).read("missing")


def test_rows_to_frame_batches_and_keeps_the_schema() -> None:
    rows = ({"x": index} for index in range(25))
    frame = rows_to_frame(rows, {"x": pl.Int32()}, batch_size=10)
    assert frame.schema == pl.Schema({"x": pl.Int32()})
    assert frame.height == 25
    assert rows_to_frame([], {"x": pl.Int32()}).height == 0


def _aliases(tables: Tables, rows: list[tuple[int, str, datetime | None, datetime | None]]) -> None:
    frame = pl.DataFrame(
        rows,
        schema={
            "cik": pl.Int64(),
            "key": pl.String(),
            "known_at": pl.Datetime("us", "UTC"),
            "valid_to": pl.Datetime("us", "UTC"),
        },
        orient="row",
    )
    tables.write("aliases", "all", frame, "x")


def year(value: int) -> datetime:
    return datetime(value, 1, 1, tzinfo=UTC)


def test_a_selection_keeps_rows_known_by_its_moment_and_reads_later_ends_as_open(
    tmp_path: Path,
) -> None:
    tables = Tables(tmp_path)
    _aliases(
        tables,
        [
            (1, "a", year(2020), year(2023)),
            (1, "b", year(2023), None),
            (1, "t", year(2019), None),
            (2, "c", None, None),
        ],
    )

    def keys(rows: Rows) -> list[tuple[str, datetime | None]]:
        return tables.select("aliases", rows).select("key", "valid_to").rows()

    def as_of(cik: int | list[int], moment: datetime) -> Rows:
        return Rows.of(where={"cik": cik}, known="known_at", at=moment, ends=["valid_to"])

    assert keys(as_of(1, year(2021))) == [("t", None), ("a", None)]
    assert keys(as_of(1, year(2024))) == [("t", None), ("a", year(2023)), ("b", None)]
    # A row without a Knowledge time counts as always known.
    assert keys(as_of(2, year(1990))) == [("c", None)]
    assert keys(as_of([1, 2], year(2019))) == [("t", None), ("c", None)]
    assert keys(as_of(3, year(2024))) == []
    window = Rows.of(where={"cik": 1}, known="known_at", at=year(2022), since=year(2020))
    assert tables.select("aliases", window).get_column("key").to_list() == ["a"]
    with pytest.raises(ValueError, match="Knowledge time"):
        Rows.of(at=year(2020))


def test_a_selections_digest_changes_only_with_the_rows_it_reads(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    before = [(1, "a", year(2020), year(2023)), (2, "c", year(2020), None)]
    selection = Rows.of(where={"cik": 1}, known="known_at", at=year(2021), ends=["valid_to"])
    whole = Rows.of(known="known_at", at=year(2021), ends=["valid_to"])
    _aliases(tables, before)
    digests = tables.view_digest("aliases", selection), tables.view_digest("aliases", whole)

    # Facts learnt after the moment: a later row, another key's row, a later end.
    _aliases(tables, [(1, "a", year(2020), year(2022)), (1, "b", year(2023), None), before[1]])
    assert (tables.view_digest("aliases", selection), tables.view_digest("aliases", whole)) == (
        digests
    )
    _aliases(tables, [*before, (2, "d", year(2025), None)])
    assert tables.view_digest("aliases", whole) == digests[1]

    # A row known by the moment, or an end by it, changes what the partition read.
    _aliases(tables, [(1, "a", year(2020), year(2020)), before[1]])
    assert tables.view_digest("aliases", selection) != digests[0]
    _aliases(tables, [*before, (1, "e", year(2021), None)])
    assert tables.view_digest("aliases", selection) != digests[0]
    assert tables.view_digest("aliases", whole) != digests[1]

    # The same rows give the same digest in another store.
    other = Tables(tmp_path / "other")
    _aliases(other, before)
    assert other.view_digest("aliases", selection) == digests[0]


def test_a_selection_reads_only_its_columns(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    frame = pl.DataFrame({"cik": [1, 2], "symbol": ["A", "B"], "close": [1.0, 2.0]})
    tables.write("prices", "all", frame, "x")
    rows = Rows.of(where={"cik": 1}, columns=["symbol"])
    digest = tables.view_digest("prices", rows)
    assert tables.select("prices", rows).columns == ["symbol", "cik"]
    tables.write("prices", "all", frame.with_columns(pl.col("close") * 2), "x")
    assert tables.view_digest("prices", rows) == digest


def test_writers_of_a_partition_at_once_leave_one_whole_file(tmp_path: Path) -> None:
    tables = Tables(tmp_path)
    frames = [pl.DataFrame({"n": list(range(n, n + 200_000))}) for n in range(8)]

    def write(frame: pl.DataFrame) -> None:
        tables.write("d", "p", frame, "f")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, frames))

    assert any(tables.read("d", ["p"]).equals(frame) for frame in frames)
    assert [path.name for path in tmp_path.joinpath("d").iterdir()] == ["p.parquet"]
