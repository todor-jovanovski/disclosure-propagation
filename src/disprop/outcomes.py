"""Outcomes of Events as cumulative abnormal returns (spec 4.3): Source reaction, Transfer, Drift.

Each measured firm, the Source itself, a Target or a control firm, is measured on its primary
security of Day 0, with Day 0's estimates for every session, as an event study does: the market
model over the Announcement window (the Source reaction for the Source, Transfer for the others)
and over Day 0 to +1 (Transfer's robustness window), the Fama-French model over each Drift
horizon. A Drift horizon starts after the Announcement window closes, so Drift never overlaps
Transfer; for an Event whose window is Day 0 alone it is Days +1 to +h.

A Target qualifies if its price was at least $5 at the close before Day 0 and it traded on Day 0.
A firm whose trading ends inside a horizon keeps the abnormal returns through its last session and
is flagged: an acquired firm's last close already sits at the deal's terms, and a firm delisted for
its performance takes its replacement return on the session after (`disprop.delistings`). An
outcome whose window the prices do not cover to its end yet is unknown, and Drift waits for the
factors too, which are published up to two months late.
Nothing here may run on the store before the Pre-registration tag (`preregistration`).
"""

from collections.abc import Sequence
from dataclasses import dataclass

import polars as pl

from disprop.sessions import with_ordinals
from disprop.steps.abnormal import event_abnormal_returns, security_panels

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
    # The close of the firm's latest session before Day 0, once for a firm with several roles.
    previous = (
        rows.select("event_id", "cik", "day0")
        .unique()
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


@dataclass(frozen=True)
class _Outcome:
    """An outcome's column, the one that counts its sessions, and what it sums: an abnormal return
    over the sessions from `first` to `last` after Day 0."""

    name: str
    days: str
    summed: str
    first: pl.Expr
    last: pl.Expr


def _measured_outcomes(horizons: Sequence[int]) -> list[_Outcome]:
    end = pl.col("window_offset")
    return [
        _Outcome("announcement_car", "announcement_days", "ar_market", pl.lit(0), end),
        _Outcome("day01_car", "day01_days", "ar_market", pl.lit(0), pl.lit(ROBUSTNESS_OFFSET)),
        *(
            _Outcome(f"drift_{h}", f"drift_{h}_days", "ar_factors", end + 1, end + h)
            for h in horizons
        ),
    ]


def _window_sums(
    ars: pl.DataFrame, windows: pl.DataFrame, measured: Sequence[_Outcome]
) -> pl.DataFrame:
    """One security's outcomes over each of its windows (`day0_ordinal`, `window_offset`), from its
    abnormal returns by Day 0 and `offset` from it."""
    sums = []
    for outcome in measured:
        inside = pl.col("offset").is_between(outcome.first, outcome.last)
        value = pl.col(outcome.summed).filter(inside)
        sums += [value.sum().alias(outcome.name), value.count().alias(outcome.days)]
    return windows.join(ars, on="day0_ordinal").group_by("day0_ordinal", "window_offset").agg(sums)


def outcomes(
    measured: pl.DataFrame,
    panel: pl.DataFrame,
    returns: pl.DataFrame,
    market: pl.DataFrame,
    factors: pl.DataFrame,
    sessions: pl.DataFrame,
    finals: pl.DataFrame,
    horizons: Sequence[int] = HORIZONS,
) -> pl.DataFrame:
    """The outcomes of each measured row (`event_id`, `cik`, `role`, `day0`, `window_end`).

    `panel` is the Universe table's company panel, `returns` every security's returns
    (`security`, `session`, `ret`, `gap`, suspect sessions left out), `market` the market's
    one-session returns, `factors` the daily factors with the risk-free rate and `finals` the
    performance delistings' replacement returns (`security`, `final_return`).
    """
    rows = _measured_securities(_window_ordinals(measured, sessions), panel)
    widest = rows.get_column("window_offset").max()
    longest = (widest if isinstance(widest, int) else 0) + max(horizons)
    # Many rows measure one window of a security, as a Target with two roles or several Events of
    # one day do: each window is summed once, and one security's sessions are held at a time.
    keys = ["security", "day0_ordinal", "window_offset"]
    windows = (
        rows.filter(pl.col("security").is_not_null())
        .select(keys)
        .unique()
        .partition_by("security", as_dict=True, include_key=False)
    )
    measured_outcomes = _measured_outcomes(horizons)
    summed = [
        pl.DataFrame(
            schema={
                **{key: rows.schema[key] for key in keys},
                **{outcome.name: pl.Float64() for outcome in measured_outcomes},
                **{outcome.days: pl.UInt32() for outcome in measured_outcomes},
            }
        )
    ]
    for security, sec_panel in security_panels(
        returns.filter(pl.col("security").is_in([key for (key,) in windows])),
        market,
        factors,
        sessions,
    ):
        own = windows[(security,)]
        day0s = own.get_column("day0_ordinal").unique().sort().to_numpy()
        ars = event_abnormal_returns(sec_panel, day0s, longest)
        sums = _window_sums(ars, own, measured_outcomes)
        summed.append(sums.with_columns(pl.lit(security).alias("security")))
    rows = rows.join(pl.concat(summed, how="diagonal"), on=keys, how="left")
    # A security whose returns end before the data do stopped trading.
    data_end = returns.get_column("session").max()
    last_session = (
        returns.group_by("security")
        .agg(pl.col("session").max().alias("ends_on"))
        .filter(pl.col("ends_on") < data_end)
    )
    result = (
        rows.join(last_session, on="security", how="left")
        .join(finals.select("security", "final_return"), on="security", how="left")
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
    # The last session that each abnormal return covers, and the session after the security's last
    # one, which carries its final return, all from Day 0.
    known_until = {
        "ar_market": data_end,
        "ar_factors": pl.Series([data_end, factors.get_column("date").max()]).min(),
    }
    covered = {
        name: sessions.filter(pl.col("session") <= day).height - 1 - pl.col("day0_ordinal")
        for name, day in known_until.items()
    }
    after = pl.col("ends_ordinal").cast(pl.Int64) + 1 - pl.col("day0_ordinal")
    expressions = []
    for outcome in measured_outcomes:
        final = (
            pl.when(after.is_between(outcome.first, outcome.last))
            .then(pl.col("final_return"))
            .otherwise(None)
        )
        # A sum over a window without any abnormal return or final return is unknown, not zero.
        summed_up = (pl.col(outcome.days) > 0) | final.is_not_null()
        expressions += [
            pl.when(summed_up & (outcome.last <= covered[outcome.summed]))
            .then(pl.col(outcome.name).fill_null(0.0) + final.fill_null(0.0))
            .alias(outcome.name),
            pl.col(outcome.days).fill_null(0),
        ]
    result = result.with_columns(expressions)
    return result.select(OUTCOMES_SCHEMA.keys()).cast(pl.Schema(OUTCOMES_SCHEMA))
