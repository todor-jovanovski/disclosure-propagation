"""Baseline ranges for every company and session, and how often they have held (spec 12)."""

import polars as pl

from disprop import checks
from disprop.baseline_ranges import (
    COVERAGES,
    HALF_LIFE,
    HORIZONS,
    calibration,
    event_days,
    outcomes,
    size_groups,
    volatility,
)
from disprop.pipeline import Context, Step

BASELINE_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "session": pl.Date(),
    "security": pl.String(),
    # Daily volatility known at the session's close.
    "sigma": pl.Float64(),
    "size_group": pl.Int8(),
    # Multipliers: the range for h days at coverage c is plus or minus q_c_hd * sigma * sqrt(h).
    **{
        f"q{round(coverage * 100)}_{horizon}d": pl.Float64()
        for horizon in HORIZONS
        for coverage in COVERAGES
    },
}

BASELINE_COVERAGE_SCHEMA: dict[str, pl.DataType] = {
    # The last session of the ranges' horizon, at whose close they are known to have held.
    "resolved": pl.Date(),
    "horizon": pl.Int32(),
    "coverage": pl.Float64(),
    "size_group": pl.Int8(),
    "ranges": pl.UInt32(),
    "covered": pl.UInt32(),
}


def baseline_ranges(universe: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Volatility and calibrated multipliers per company and session.

    `universe` holds (cik, session, security, ret, market_cap, in_universe); `events` (cik, day0,
    window_end).
    """
    frame = size_groups(outcomes(volatility(event_days(universe, events), HALF_LIFE)))
    multipliers = calibration(frame)
    ranged = frame.with_columns(pl.col("session").dt.truncate("1mo").alias("month"))
    for horizon in HORIZONS:
        for coverage in COVERAGES:
            column = f"q{round(coverage * 100)}_{horizon}d"
            chosen = multipliers.filter(
                pl.col("horizon") == horizon, pl.col("coverage") == coverage
            ).select("month", "size_group", pl.col("multiplier").alias(column))
            ranged = ranged.join(chosen, on=["month", "size_group"], how="left")
    return ranged.select(BASELINE_SCHEMA.keys()).cast(pl.Schema(BASELINE_SCHEMA))


def baseline_coverage(
    ranges: pl.DataFrame, returns: pl.DataFrame, events: pl.DataFrame
) -> pl.DataFrame:
    """How many ranges resolved at each session and how many held their return, over windows
    without the company's own Events, as they are calibrated: the ranges' Track record.

    `ranges` is the `baseline_ranges` table, `returns` the Universe's (cik, session, ret).
    """
    frame = outcomes(event_days(returns, events)).join(
        ranges.drop("security"), on=["cik", "session"]
    )
    parts = []
    for horizon in HORIZONS:
        for coverage in COVERAGES:
            half = pl.col(f"q{round(coverage * 100)}_{horizon}d") * pl.col("sigma") * horizon**0.5
            moved = pl.col(f"ret_{horizon}d")
            parts.append(
                frame.filter(~pl.col(f"event_{horizon}d"), moved.is_not_null(), half.is_not_null())
                .group_by(pl.col(f"resolved_{horizon}d").alias("resolved"), "size_group")
                .agg(pl.len().alias("ranges"), (moved.abs() <= half).sum().alias("covered"))
                .with_columns(pl.lit(horizon).alias("horizon"), pl.lit(coverage).alias("coverage"))
            )
    return (
        pl.concat(parts)
        .select(BASELINE_COVERAGE_SCHEMA.keys())
        .cast(pl.Schema(BASELINE_COVERAGE_SCHEMA))
        .sort("resolved", "horizon", "coverage", "size_group")
    )


def _events(context: Context) -> pl.DataFrame:
    return context.tables.read("event_filings").select("cik", "day0", "window_end")


def _baseline_coverage(context: Context, _: str) -> pl.DataFrame:
    returns = context.tables.read("universe", columns=("cik", "session", "ret"))
    return baseline_coverage(context.tables.read("baseline_ranges"), returns, _events(context))


def _baseline_ranges(context: Context, _: str) -> pl.DataFrame:
    universe = (
        pl.scan_parquet(context.tables.glob("universe"))
        .select("cik", "session", "security", "ret", "market_cap", "in_universe")
        .collect()
    )
    return baseline_ranges(universe, _events(context)).sort("session", "cik")


BASELINE_RANGES = Step(
    name="baseline_ranges",
    version="2",
    compute=_baseline_ranges,
    partitions=lambda _: ["all"],
    inputs=("universe", "event_filings"),
    checks=(
        checks.schema(BASELINE_SCHEMA),
        checks.not_null("cik", "session", "size_group"),
        checks.unique("cik", "session"),
        checks.in_range("sigma", 0.0),
    ),
)

BASELINE_COVERAGE = Step(
    name="baseline_coverage",
    version="1",
    compute=_baseline_coverage,
    partitions=lambda _: ["all"],
    inputs=("baseline_ranges", "universe", "event_filings"),
    checks=(
        checks.schema(BASELINE_COVERAGE_SCHEMA),
        checks.not_null(*BASELINE_COVERAGE_SCHEMA),
        checks.unique("resolved", "horizon", "coverage", "size_group"),
    ),
)

STEPS = (BASELINE_RANGES, BASELINE_COVERAGE)
