"""Baseline ranges for every company and session (spec 12): the step over the Universe table."""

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


def _baseline_ranges(context: Context, _: str) -> pl.DataFrame:
    universe = (
        pl.scan_parquet(context.tables.glob("universe"))
        .select("cik", "session", "security", "ret", "market_cap", "in_universe")
        .collect()
    )
    events = context.tables.read("event_filings").select("cik", "day0", "window_end")
    return baseline_ranges(universe, events).sort("session", "cik")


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

STEPS = (BASELINE_RANGES,)
