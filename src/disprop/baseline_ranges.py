"""Baseline ranges: calibrated ranges for a holding's next 1 and 5 trading days (spec 12, ADR-0014).

A company's daily volatility is an exponentially weighted average of its squared returns, known at
each session's close. A range is the volatility scaled to the horizon times a multiplier that
conformal calibration sets: the empirical quantile of standardized absolute horizon returns over
the 12 months of outcomes resolved before the month starts, on windows without the company's own
Events, separately per size tercile, so that coverage holds on ordinary days and Events widen or
shift the range on top.
"""

import math
from collections.abc import Sequence
from datetime import date

import polars as pl

HORIZONS = (1, 5)
COVERAGES = (0.80, 0.95)
CALIBRATION_MONTHS = 12
# A volatility needs this many returns before it is reported.
MIN_OBSERVATIONS = 60
# The half-life in sessions, fixed on the development sample before the freeze (spec 21): the
# lowest QLIKE loss of next-day variance forecasts on days without Events, 2021-2023.
HALF_LIFE = 20.0
HALF_LIFE_GRID = (10.0, 15.0, 20.0, 30.0, 45.0, 60.0, 90.0, 120.0)


def volatility(returns: pl.DataFrame, half_life: float) -> pl.DataFrame:
    """Add `sigma`, the daily volatility known at each session's close, per company.

    `returns` holds (cik, session, ret), with null for a session without a usable return.
    """
    observations = pl.col("ret").is_not_null().cum_sum().over("cik")
    variance = (
        pl.col("ret")
        .pow(2)
        .ewm_mean(half_life=half_life, adjust=True, ignore_nulls=True)
        .forward_fill()
        .over("cik")
    )
    return returns.sort("cik", "session").with_columns(
        pl.when(observations >= MIN_OBSERVATIONS).then(variance.sqrt()).alias("sigma")
    )


def event_days(sessions: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Add `event_day`: whether a session falls in one of the company's Announcement windows.

    `events` holds (cik, day0, window_end).
    """
    windows = events.select("cik", "day0", "window_end").sort("day0")
    return (
        sessions.sort("session")
        .join_asof(windows, left_on="session", right_on="day0", by="cik", check_sortedness=False)
        .with_columns(
            pl.col("session").le(pl.col("window_end")).fill_null(False).alias("event_day")
        )
        .drop("day0", "window_end")
        .sort("cik", "session")
    )


def outcomes(frame: pl.DataFrame, horizons: Sequence[int] = HORIZONS) -> pl.DataFrame:
    """Add each horizon's compounded return after the session, its end and whether an Event
    falls in it: `ret_{h}d`, `resolved_{h}d`, `event_{h}d`."""
    log = pl.col("ret").log1p()
    columns = []
    for horizon in horizons:
        columns += [
            (log.rolling_sum(horizon).shift(-horizon).over("cik").exp() - 1).alias(
                f"ret_{horizon}d"
            ),
            pl.col("session").shift(-horizon).over("cik").alias(f"resolved_{horizon}d"),
            pl.col("event_day")
            .cast(pl.Int8)
            .rolling_max(horizon)
            .shift(-horizon)
            .over("cik")
            .cast(pl.Boolean)
            .alias(f"event_{horizon}d"),
        ]
    return frame.sort("cik", "session").with_columns(columns)


def size_groups(frame: pl.DataFrame) -> pl.DataFrame:
    """Add `size_group`: the size tercile, 1 smallest to 3 largest, by the session's breakpoints
    among the Universe's companies with a market value, or 0 when the market value is unknown.

    `frame` holds (session, market_cap, in_universe). A company outside the Universe is placed by
    the same breakpoints, so a tercile is the same size range wherever it is used.
    """
    members = frame.filter(pl.col("in_universe"), pl.col("market_cap").is_not_null())
    # The largest values of the bottom and middle terciles, the n Universe values ranked 1 to n
    # and rank r falling in tercile ceil(3r / (n + 1)).
    count, ranked = pl.len().cast(pl.Int64), pl.col("market_cap").sort()
    breakpoints = members.group_by("session").agg(
        pl.when(count >= 2).then(ranked.get(((count + 1) // 3 - 1).clip(0))).alias("_low"),
        ranked.get(2 * (count + 1) // 3 - 1).alias("_mid"),
    )
    cap = pl.col("market_cap")
    return (
        frame.join(breakpoints, on="session", how="left")
        .with_columns(
            pl.when(cap.is_null() | pl.col("_mid").is_null())
            .then(pl.lit(0, pl.Int8))
            .when(cap <= pl.col("_low"))
            .then(pl.lit(1, pl.Int8))
            .when(cap <= pl.col("_mid"))
            .then(pl.lit(2, pl.Int8))
            .otherwise(pl.lit(3, pl.Int8))
            .alias("size_group")
        )
        .drop("_low", "_mid")
    )


def _months(first: date, last: date) -> list[date]:
    months, current = [], date(first.year, first.month, 1)
    while current <= last:
        months.append(current)
        current = date(current.year + (current.month == 12), current.month % 12 + 1, 1)
    return months


def _shift_months(day: date, months: int) -> date:
    index = day.year * 12 + day.month - 1 - months
    return date(index // 12, index % 12 + 1, 1)


def conformal_level(coverage: float, count: int) -> float:
    """The finite-sample conformal quantile level for a calibration set of `count` scores."""
    return min(1.0, math.ceil((count + 1) * coverage) / count)


def calibration(frame: pl.DataFrame) -> pl.DataFrame:
    """Multipliers per month, horizon, size group and coverage from scores resolved before the
    month, over the preceding calibration months, on windows without Events."""
    first, last = frame.get_column("session").min(), frame.get_column("session").max()
    if not isinstance(first, date) or not isinstance(last, date):
        return pl.DataFrame()
    rows = []
    for horizon in HORIZONS:
        scores = (
            frame.filter(~pl.col(f"event_{horizon}d"), pl.col("sigma") > 0)
            .select(
                "size_group",
                pl.col(f"resolved_{horizon}d").alias("resolved"),
                (pl.col(f"ret_{horizon}d").abs() / (pl.col("sigma") * math.sqrt(horizon))).alias(
                    "score"
                ),
            )
            .drop_nulls()
        )
        for month in _months(first, last):
            window = scores.filter(
                pl.col("resolved") < month,
                pl.col("resolved") >= _shift_months(month, CALIBRATION_MONTHS),
            )
            for (group,), part in window.group_by("size_group"):
                values = part.get_column("score")
                for coverage in COVERAGES:
                    level = conformal_level(coverage, values.len())
                    rows.append(
                        {
                            "month": month,
                            "horizon": horizon,
                            "size_group": group,
                            "coverage": coverage,
                            "multiplier": values.quantile(level, "higher"),
                            "calibration_count": values.len(),
                        }
                    )
    return pl.DataFrame(rows)


def qlike(frame: pl.DataFrame, half_life: float, first: date, last: date) -> float:
    """The mean QLIKE loss of next-day variance forecasts on days without Events (Patton 2011),
    for forecasts made from `first` to `last`.

    `frame` holds (cik, session, ret, event_day), with history before `first` to warm up.
    """
    scored = outcomes(volatility(frame, half_life), (1,)).filter(
        pl.col("session").is_between(first, last),
        ~pl.col("event_1d"),
        pl.col("sigma") > 0,
        pl.col("ret_1d").is_not_null(),
    )
    variance = pl.col("sigma").pow(2)
    loss = pl.col("ret_1d").pow(2) / variance + variance.log()
    return float(scored.select(loss.mean()).item())
