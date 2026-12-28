from datetime import datetime

import polars as pl

from disprop import checks


def test_schema_reports_missing_extra_and_wrong_types() -> None:
    frame = pl.DataFrame({"a": [1], "b": ["x"]})
    assert checks.schema({"a": pl.Int64(), "b": pl.String()})(frame) == []
    [failure] = checks.schema({"a": pl.String(), "c": pl.Int64()})(frame)
    assert "missing=['c']" in failure
    assert "extra=['b']" in failure
    assert "a: Int64 != String" in failure


def test_not_null_unique_and_range() -> None:
    frame = pl.DataFrame({"a": [1, 1, None], "b": [0.5, 2.0, -1.0]})
    assert checks.not_null("a")(frame) == ["a: 1 nulls"]
    assert checks.unique("a")(frame) == ["['a']: 1 duplicate rows"]
    assert checks.in_range("b", 0, 1)(frame) == ["b: 1 values below 0", "b: 1 values above 1"]


def test_leakage_check_rejects_inputs_known_at_or_after_the_moment() -> None:
    frame = pl.DataFrame(
        {
            "knowledge_time": [datetime(2024, 1, 1, 9), datetime(2024, 1, 1, 10)],
            "moment": [datetime(2024, 1, 1, 10), datetime(2024, 1, 1, 10)],
        }
    )
    assert checks.knowledge_before("knowledge_time", "moment")(frame.head(1)) == []
    [failure] = checks.knowledge_before("knowledge_time", "moment")(frame)
    assert failure.startswith("lookahead: 1 rows")


def test_an_input_known_at_the_moment_itself_may_be_used_where_it_decides_it() -> None:
    known = [datetime(2024, 1, 1, 9), datetime(2024, 1, 1, 10), datetime(2024, 1, 1, 11)]
    frame = pl.DataFrame({"known_at": known, "moment": [datetime(2024, 1, 1, 10)] * 3})
    assert checks.known_by("known_at", "moment")(frame.head(2)) == []
    [failure] = checks.known_by("known_at", "moment")(frame)
    assert failure == "lookahead: 1 rows with known_at after moment"
