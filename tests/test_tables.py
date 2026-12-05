from pathlib import Path

import polars as pl
import pytest

from disprop.tables import Tables, rows_to_frame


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
