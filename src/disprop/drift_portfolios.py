"""Is content-conditioned Drift large enough to matter (H3e's economic check, spec 10)?

A calendar-time portfolio (Jaffe 1974; Mandelker 1974; Fama 1998) holds every Target whose Event's
shocks predict a rise and sells short every one they predict to fall, equally weighted, from the
session after the Announcement window closes through the Drift horizon, so overlapping Events become
one return a day. Its mean is its intercept on the five factors and momentum, with Newey and West's
(1987) errors over the horizon, before and after costs. A position pays half the effective spread
when it opens and when it closes, estimated from daily highs, lows and closes (Abdi and Ranaldo
2017) in the month before. A firm delisted for its performance inside the horizon also returns its
replacement return (`disprop.delistings`), as its Drift does.

`effective_spreads` reads prices alone; the portfolios read returns after Events, so they wait for
the Pre-registration tag.
"""

import numpy as np
import polars as pl

FACTOR_COLUMNS = ("mkt_rf", "smb", "hml", "rmw", "cma", "mom")
# A month's estimate needs this many pairs of sessions.
MIN_PAIRS = 12
# Below this many positions on either side a day's portfolio is one firm's story.
MIN_POSITIONS = 5

EFFECTIVE_SPREADS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    # The month's first day.
    "month": pl.Date(),
    # The proportional effective spread, a round trip's cost.
    "spread": pl.Float64(),
    "pairs": pl.UInt32(),
}
DRIFT_PORTFOLIOS_SCHEMA: dict[str, pl.DataType] = {
    "horizon": pl.Int32(),
    # gross or net of costs.
    "costs": pl.String(),
    "sessions": pl.UInt32(),
    "positions": pl.Float64(),
    # Per session.
    "mean": pl.Float64(),
    "alpha": pl.Float64(),
    "se": pl.Float64(),
    "t": pl.Float64(),
    "mean_spread": pl.Float64(),
}


def effective_spreads(bars: pl.DataFrame) -> pl.DataFrame:
    """Each security's spread by month: the root of four times the mean of (c - m)(c - m'), with c
    the log close and m and m' the log mid-ranges of its session and the next, or zero where that
    mean is negative. Averaging the month first keeps large firms' spreads small: the paper's other
    form, a root a session, gives the largest fifth of firms a median of 0.64% against 0.19%.

    `bars` holds the traded sessions' `security`, `session`, `high`, `low` and `close`.
    """
    middle = (pl.col("high").log() + pl.col("low").log()) / 2
    closes = bars.sort("security", "session").with_columns(
        pl.col("close").log().alias("_close"), middle.alias("_middle")
    )
    products = closes.with_columns(
        (
            (pl.col("_close") - pl.col("_middle"))
            * (pl.col("_close") - pl.col("_middle").shift(-1).over("security"))
        ).alias("_product")
    ).filter(pl.col("_product").is_finite())
    return (
        products.group_by("security", pl.col("session").dt.truncate("1mo").alias("month"))
        .agg(pl.col("_product").mean().alias("_mean"), pl.len().alias("pairs"))
        .filter(pl.col("pairs") >= MIN_PAIRS)
        .with_columns((4 * pl.col("_mean")).clip(0.0).sqrt().clip(upper_bound=1.0).alias("spread"))
        .select(EFFECTIVE_SPREADS_SCHEMA.keys())
        .cast(pl.Schema(EFFECTIVE_SPREADS_SCHEMA))
        .sort("security", "month")
    )


def positions(signals: pl.DataFrame, sessions: pl.DataFrame, horizon: int) -> pl.DataFrame:
    """Every session each position is held (`security`, `side`, `session`, `opens`, `closes`).

    `signals` holds each Event's Targets with their `security`, the Event's `window_end` and their
    `signal`, whose sign is the side.
    """
    days = sessions.select(pl.col("session").sort()).with_row_index("ordinal")
    held = signals.filter(pl.col("signal") != 0).join(
        days, left_on="window_end", right_on="session"
    )
    return (
        held.with_columns(
            pl.int_ranges(pl.col("ordinal") + 1, pl.col("ordinal") + horizon + 1).alias("on")
        )
        .explode("on")
        .select(
            "security",
            pl.col("signal").sign().alias("side"),
            pl.col("on").cast(pl.UInt32).alias("ordinal"),
            (pl.col("on") == pl.col("ordinal") + 1).alias("opens"),
            (pl.col("on") == pl.col("ordinal") + horizon).alias("closes"),
        )
        .join(days, on="ordinal")
        .drop("ordinal")
    )


def with_final_returns(
    returns: pl.DataFrame, finals: pl.DataFrame, sessions: pl.DataFrame
) -> pl.DataFrame:
    """The returns (`security`, `session`, `ret`) with each performance delisting's replacement
    return on the session after its security's last one."""
    days = sessions.select(pl.col("session").sort()).with_columns(
        pl.col("session").shift(-1).alias("after")
    )
    ended = finals.join(days, left_on="last_session", right_on="session").select(
        "security", pl.col("after").alias("session"), pl.col("final_return").alias("ret")
    )
    return pl.concat([returns.select("security", "session", "ret"), ended.drop_nulls("session")])


def portfolio_returns(
    held: pl.DataFrame, returns: pl.DataFrame, spreads: pl.DataFrame
) -> pl.DataFrame:
    """The long side's mean return less the short side's, on every session with enough of both
    (`session`, `gross`, `net`, `positions`, `spread`)."""
    typical = spreads.get_column("spread").median()
    priced = (
        held.join(returns, on=["security", "session"])
        .with_columns(pl.col("session").dt.truncate("1mo").dt.offset_by("-1mo").alias("month"))
        .join(spreads.select("security", "month", "spread"), on=["security", "month"], how="left")
        .with_columns(pl.col("spread").fill_null(typical))
        .with_columns(
            (
                (pl.col("opens").cast(pl.Int8) + pl.col("closes").cast(pl.Int8))
                * pl.col("spread")
                / 2
            ).alias("cost")
        )
    )
    sides = priced.group_by("session", "side").agg(
        pl.col("ret").mean(), pl.col("cost").mean(), pl.col("spread").mean(), pl.len().alias("n")
    )
    long, short = (sides.filter(pl.col("side") == side).drop("side") for side in (1, -1))
    return (
        long.join(short, on="session", suffix="_short")
        .filter(pl.min_horizontal("n", "n_short") >= MIN_POSITIONS)
        .select(
            "session",
            (pl.col("ret") - pl.col("ret_short")).alias("gross"),
            (pl.col("ret") - pl.col("ret_short") - pl.col("cost") - pl.col("cost_short")).alias(
                "net"
            ),
            (pl.col("n") + pl.col("n_short")).alias("positions"),
            ((pl.col("spread") + pl.col("spread_short")) / 2).alias("spread"),
        )
        .sort("session")
    )


def alpha(series: np.ndarray, factors: np.ndarray, lags: int) -> tuple[float, float]:
    """The intercept of a return series on the factors and its Newey-West standard error."""
    design = np.column_stack([np.ones(len(series)), factors])
    bread = np.linalg.inv(design.T @ design)
    coefficients = bread @ design.T @ series
    scores = design * (series - design @ coefficients)[:, None]
    meat = scores.T @ scores
    for lag in range(1, lags + 1):
        shared = scores[lag:].T @ scores[:-lag]
        meat += (1 - lag / (lags + 1)) * (shared + shared.T)
    return float(coefficients[0]), float(np.sqrt((bread @ meat @ bread)[0, 0]))


def drift_portfolios(
    signals: pl.DataFrame,
    returns: pl.DataFrame,
    spreads: pl.DataFrame,
    factors: pl.DataFrame,
    sessions: pl.DataFrame,
    horizons: tuple[int, ...] = (5, 20),
) -> pl.DataFrame:
    """The calendar-time portfolio of each Drift horizon, before and after costs."""
    rows = []
    for horizon in horizons:
        series = portfolio_returns(positions(signals, sessions, horizon), returns, spreads).join(
            factors.rename({"date": "session"}), on="session"
        )
        # More sessions than the regression has terms by a margin, or no estimate.
        if series.height < 10 * len(FACTOR_COLUMNS):
            continue
        regressors = series.select(FACTOR_COLUMNS).to_numpy()
        for costs in ("gross", "net"):
            values = series.get_column(costs).to_numpy()
            estimate, error = alpha(values, regressors, horizon)
            rows.append(
                {
                    "horizon": horizon,
                    "costs": costs,
                    "sessions": series.height,
                    "positions": series.get_column("positions").mean(),
                    "mean": float(values.mean()),
                    "alpha": estimate,
                    "se": error,
                    "t": estimate / error,
                    "mean_spread": series.get_column("spread").mean(),
                }
            )
    return pl.DataFrame(rows, schema=DRIFT_PORTFOLIOS_SCHEMA)
