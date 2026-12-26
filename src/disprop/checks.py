"""Checks run on every partition a step produces; a failure blocks the partition.

A check returns a list of failure messages, empty when the frame passes.
"""

from collections.abc import Callable, Mapping

import polars as pl

Check = Callable[[pl.DataFrame], list[str]]


def schema(expected: Mapping[str, pl.DataType]) -> Check:
    def check(frame: pl.DataFrame) -> list[str]:
        actual = dict(frame.schema)
        if actual == dict(expected):
            return []
        missing = sorted(set(expected) - set(actual))
        extra = sorted(set(actual) - set(expected))
        wrong = sorted(
            f"{name}: {actual[name]} != {dtype}"
            for name, dtype in expected.items()
            if name in actual and actual[name] != dtype
        )
        return [f"schema mismatch: missing={missing} extra={extra} wrong_types={wrong}"]

    return check


def not_null(*columns: str) -> Check:
    def check(frame: pl.DataFrame) -> list[str]:
        return [
            f"{column}: {count} nulls"
            for column in columns
            if (count := frame.get_column(column).null_count()) > 0
        ]

    return check


def unique(*columns: str) -> Check:
    def check(frame: pl.DataFrame) -> list[str]:
        duplicates = frame.height - frame.select(columns).unique().height
        return [f"{list(columns)}: {duplicates} duplicate rows"] if duplicates else []

    return check


def in_range(column: str, low: float | None = None, high: float | None = None) -> Check:
    def check(frame: pl.DataFrame) -> list[str]:
        values = frame.get_column(column)
        failures = []
        if low is not None and (below := (values < low).sum()) > 0:
            failures.append(f"{column}: {below} values below {low}")
        if high is not None and (above := (values > high).sum()) > 0:
            failures.append(f"{column}: {above} values above {high}")
        return failures

    return check


def knowledge_before(knowledge_time: str, prediction_moment: str) -> Check:
    """The leakage test: every input must be knowable strictly before the moment it is used at."""

    def check(frame: pl.DataFrame) -> list[str]:
        leaked = frame.filter(pl.col(knowledge_time) >= pl.col(prediction_moment)).height
        if leaked == 0:
            return []
        return [f"lookahead: {leaked} rows with {knowledge_time} at or after {prediction_moment}"]

    return check


def known_by(knowledge_time: str, moment: str) -> Check:
    """The leakage test for inputs decided at a moment itself: none may become known after it."""

    def check(frame: pl.DataFrame) -> list[str]:
        leaked = frame.filter(pl.col(knowledge_time) > pl.col(moment)).height
        return [f"lookahead: {leaked} rows with {knowledge_time} after {moment}"] if leaked else []

    return check
