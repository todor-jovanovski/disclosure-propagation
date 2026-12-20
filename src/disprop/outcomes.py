"""Outcomes of Events as cumulative abnormal returns (spec 4.3): Source reaction, Transfer, Drift.

Each measured firm, the Source itself, a Target or a control firm, is measured on its primary
security of Day 0, with Day 0's estimates for every session, as an event study does: the market
model over the Announcement window (the Source reaction for the Source, Transfer for the others)
and over Day 0 to +1 (Transfer's robustness window), the Fama-French model over each Drift
horizon. A Drift horizon starts after the Announcement window closes, so Drift never overlaps
Transfer; for an Event whose window is Day 0 alone it is Days +1 to +h.

A Target qualifies if its price was at least $5 at the close before Day 0 and it traded on Day 0.
A firm whose trading ends inside a Drift horizon keeps the abnormal returns through its last
session, which carries the final return its merger terms or worthless removal give, and is flagged.
Nothing here may run on the store before the Pre-registration tag (`preregistration`).
"""

from collections.abc import Sequence

import numpy as np
import polars as pl

from disprop.steps.abnormal import event_abnormal_returns, security_panels
from disprop.steps.securities import with_ordinals

HORIZONS = (5, 20)
MIN_PRICE = 5.0
# Transfer's robustness window: Day 0 and the session after it.
ROBUSTNESS_OFFSET = 1

OUTCOMES_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "role": pl.String(),
    "security": pl.String(),
    "close_before": pl.Float64(),
    "traded_day0": pl.Boolean(),
    "qualified": pl.Boolean(),
    "window_sessions": pl.Int32(),
    "announcement_car": pl.Float64(),
    "announcement_days": pl.Int32(),
    "day01_car": pl.Float64(),
    "drift_5": pl.Float64(),
    "drift_5_days": pl.Int32(),
    "drift_20": pl.Float64(),
    "drift_20_days": pl.Int32(),
    "ended_in_horizon": pl.Boolean(),
}


def _window_ordinals(measured: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Each measured row with the ordinals of its Day 0 and of its window's last session."""
    with_day0 = with_ordinals(measured, sessions, "day0")
    return with_ordinals(with_day0, sessions, "window_end").with_columns(
        (pl.col("window_end_ordinal") - pl.col("day0_ordinal"))
        .cast(pl.Int32)
        .alias("window_offset")
    )


def _measured_securities(measured: pl.DataFrame, panel: pl.DataFrame) -> pl.DataFrame:
    """Each measured row's primary security on Day 0, its close before Day 0 and whether it traded
    on Day 0, from the Universe panel (`session`, `cik`, `security`, `close`, `volume`)."""
    on_day0 = panel.select(
        pl.col("session").alias("day0"),
        "cik",
        "security",
        (pl.col("volume").fill_null(0) > 0).alias("traded_day0"),
    )
    rows = measured.join(on_day0, on=["day0", "cik"], how="left")
    # The close of the firm's latest session before Day 0.
    previous = (
        rows.select("event_id", "cik", "day0")
        .sort("day0")
        .join_asof(
            panel.select("cik", "session", "close").sort("session"),
            left_on="day0",
            right_on="session",
            by="cik",
            strategy="backward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
    )
    return rows.join(
        previous.select("event_id", "cik", pl.col("close").alias("close_before")),
        on=["event_id", "cik"],
        how="left",
    )


def _window_sum(column: str, low: pl.Expr, high: pl.Expr) -> tuple[pl.Expr, pl.Expr]:
    inside = pl.col("offset").is_between(low, high)
    value = pl.col(column).filter(inside)
    return value.sum(), value.count().cast(pl.Int32)


def outcomes(
    measured: pl.DataFrame,
    panel: pl.DataFrame,
    returns: pl.DataFrame,
    market: pl.DataFrame,
    factors: pl.DataFrame,
    sessions: pl.DataFrame,
    horizons: Sequence[int] = HORIZONS,
) -> pl.DataFrame:
    """The outcomes of each measured row (`event_id`, `cik`, `role`, `day0`, `window_end`).

    `panel` is the Universe table's company panel, `returns` every security's returns
    (`security`, `session`, `ret`, `gap`, suspect sessions left out), `market` the market's
    one-session returns and `factors` the daily factors with the risk-free rate.
    """
    rows = _measured_securities(_window_ordinals(measured, sessions), panel)
    widest = rows.get_column("window_offset").max()
    longest = (widest if isinstance(widest, int) else 0) + max(horizons)
    needed = rows.filter(pl.col("security").is_not_null())
    day0s = needed.group_by("security").agg(pl.col("day0_ordinal").unique())
    wanted = dict(day0s.iter_rows())
    frames = []
    for security, sec_panel in security_panels(
        returns.filter(pl.col("security").is_in(list(wanted))), market, factors, sessions
    ):
        ars = event_abnormal_returns(sec_panel, np.asarray(wanted[security]), longest)
        frames.append(ars.with_columns(pl.lit(security).alias("security")))
    ars = (
        pl.concat(frames)
        if frames
        else pl.DataFrame(
            schema={
                "day0_ordinal": pl.Int64(),
                "offset": pl.Int64(),
                "ar_market": pl.Float64(),
                "ar_factors": pl.Float64(),
                "security": pl.String(),
            }
        )
    )
    window = pl.col("window_offset")
    sums = [
        *_window_sum("ar_market", pl.lit(0), window),
        *_window_sum("ar_market", pl.lit(0), pl.lit(ROBUSTNESS_OFFSET)),
    ]
    names = ["announcement_car", "announcement_days", "day01_car", "day01_days"]
    for horizon in horizons:
        sums += [*_window_sum("ar_factors", window + 1, window + horizon)]
        names += [f"drift_{horizon}", f"drift_{horizon}_days"]
    measured_ars = (
        rows.join(ars, on=["security", "day0_ordinal"], how="left")
        .group_by("event_id", "cik", maintain_order=True)
        .agg(*[expr.alias(name) for expr, name in zip(sums, names, strict=True)])
    )
    # A security whose returns end before the data do stopped trading.
    data_end = returns.get_column("session").max()
    last_session = (
        returns.group_by("security")
        .agg(pl.col("session").max().alias("ends_on"))
        .filter(pl.col("ends_on") < data_end)
    )
    result = (
        rows.join(measured_ars, on=["event_id", "cik"], how="left")
        .join(last_session, on="security", how="left")
        .join(
            sessions.select("session").sort("session").with_row_index("ends_ordinal"),
            left_on="ends_on",
            right_on="session",
            how="left",
        )
        .with_columns(
            (pl.col("traded_day0").fill_null(False)).alias("traded_day0"),
            (pl.col("window_offset") + 1).alias("window_sessions"),
            (
                pl.col("ends_ordinal").cast(pl.Int64)
                < pl.col("day0_ordinal") + pl.col("window_offset") + max(horizons)
            )
            .fill_null(False)
            .alias("ended_in_horizon"),
        )
        .with_columns(
            (pl.col("traded_day0") & (pl.col("close_before") >= MIN_PRICE))
            .fill_null(False)
            .alias("qualified")
        )
    )
    # Sums over windows without any abnormal return are unknown, not zero.
    unknown = {
        "announcement_car": "announcement_days",
        "day01_car": "day01_days",
        **{f"drift_{h}": f"drift_{h}_days" for h in horizons},
    }
    result = result.with_columns(
        pl.when(pl.col(days) > 0).then(pl.col(value)).alias(value)
        for value, days in unknown.items()
    )
    return result.select(OUTCOMES_SCHEMA.keys()).cast(pl.Schema(OUTCOMES_SCHEMA))
