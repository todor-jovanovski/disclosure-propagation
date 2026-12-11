"""Baseline ranges for a portfolio over its next 1 and 5 trading days (spec 12).

At fixed weights a portfolio has the return series of its weighted holdings, and the exponentially
weighted variance of that series equals w'Σw for the exponentially weighted covariance Σ of the
holdings' returns, so the single-company volatility model applies to it unchanged. The multiplier
is calibrated the same way too, on the portfolio's own standardized absolute horizon returns
resolved in the 12 months before the month, at today's weights, over windows without Events: here,
windows in which the holdings inside an Announcement window make up less than a tenth of the value.
"""

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

import polars as pl

from disprop.baseline_ranges import (
    COVERAGES,
    HALF_LIFE,
    HORIZONS,
    calibration,
    event_days,
    outcomes,
    volatility,
)

# The share of the portfolio's value inside Announcement windows from which a window counts as
# one with Events; a product parameter, not a research one.
EVENT_SHARE = 0.10
# A multiplier needs this many calibration windows before a range is shown.
MIN_CALIBRATION_WINDOWS = 50


@dataclass(frozen=True)
class PortfolioRange:
    horizon: int
    coverage: float
    # The range is plus or minus this return.
    half_width: float
    calibration_windows: int


@dataclass(frozen=True)
class PortfolioRanges:
    ranges: list[PortfolioRange]
    # Why the ranges are withheld, when they are.
    withheld: str | None = None


def portfolio_series(
    returns: pl.DataFrame, events: pl.DataFrame, weights: Mapping[int, float]
) -> pl.DataFrame:
    """The portfolio's (session, ret, event_day) at fixed weights.

    `returns` holds (cik, session, ret) for the holdings and `events` their (cik, day0,
    window_end). A session on which any holding lacks a return has none.
    """
    weighted = pl.DataFrame(
        {"cik": list(weights), "weight": list(weights.values())},
        schema={"cik": pl.Int64, "weight": pl.Float64},
    )
    flagged = event_days(returns.select("cik", "session", "ret"), events).join(weighted, on="cik")
    complete = pl.col("ret").is_not_null().sum() == len(weights)
    return (
        flagged.group_by("session")
        .agg(
            pl.when(complete).then((pl.col("ret") * pl.col("weight")).sum()).alias("ret"),
            ((pl.col("event_day").cast(pl.Float64) * pl.col("weight")).sum() >= EVENT_SHARE).alias(
                "event_day"
            ),
        )
        .sort("session")
    )


def portfolio_ranges(series: pl.DataFrame, session: date) -> PortfolioRanges:
    """The portfolio's Baseline ranges at a session's close from its series through that session."""
    frame = outcomes(volatility(series.with_columns(pl.lit(0).alias("cik")), HALF_LIFE))
    sigma = frame.filter(pl.col("session") == session).get_column("sigma")
    if sigma.is_empty() or sigma[0] is None or sigma[0] <= 0:
        return PortfolioRanges([], "not enough shared price history for a volatility")
    multipliers = calibration(frame.with_columns(pl.lit(0, pl.Int8).alias("size_group")))
    month = date(session.year, session.month, 1)
    ranges = []
    for horizon in HORIZONS:
        for coverage in COVERAGES:
            chosen = (
                multipliers.filter(
                    pl.col("month") == month,
                    pl.col("horizon") == horizon,
                    pl.col("coverage") == coverage,
                )
                if multipliers.height
                else multipliers
            )
            windows = int(chosen.get_column("calibration_count")[0]) if chosen.height else 0
            if windows < MIN_CALIBRATION_WINDOWS:
                return PortfolioRanges(
                    [],
                    f"{windows} calibration windows without Events in the past 12 months, "
                    f"{MIN_CALIBRATION_WINDOWS} needed",
                )
            multiplier = float(chosen.get_column("multiplier")[0])
            ranges.append(
                PortfolioRange(
                    horizon, coverage, multiplier * sigma[0] * math.sqrt(horizon), windows
                )
            )
    return PortfolioRanges(ranges)
