"""Daily abnormal returns of every security under two benchmarks (spec 4.3).

For each security and session, both models are estimated over sessions -250 to -21 relative to it,
from one-session returns only, and need at least 120 of them:

- the market model against SPY with Dimson (1979) betas, one lead and one lag, for Announcement
  windows: abnormal = r - alpha - beta * m, with beta the sum of the three slopes;
- the Fama and French five factors plus momentum on excess returns, for Drift:
  abnormal = (r - rf) - alpha - b'f.

Estimates use only sessions at least 21 before the one they are applied to, so every row is known
before its session. The table holds no Event and is joined to none before the Pre-registration tag.
A return spanning sessions without trades (`gap`) is compared with the benchmark over the same span.
Returns marked `suspect` (a likely bad print) are left out of both estimation and the table.
"""

import numpy as np
import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.securities import with_ordinals

WINDOW_START = 250
WINDOW_END = 21
MIN_OBSERVATIONS = 120
FACTORS = ("mkt_rf", "smb", "hml", "rmw", "cma", "mom")

ABNORMAL_RETURNS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "session": pl.Date(),
    "ret": pl.Float64(),
    "market_ret": pl.Float64(),
    "alpha": pl.Float64(),
    "beta": pl.Float64(),
    "idiosyncratic_vol": pl.Float64(),
    "observations": pl.Int32(),
    "ar_market": pl.Float64(),
    "ar_factors": pl.Float64(),
}


def rolling_ols(
    y: np.ndarray, x: np.ndarray, valid: np.ndarray
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """OLS of y on x (with an intercept) over positions -WINDOW_START..-WINDOW_END of each row.

    Returns coefficients (intercept first, NaN where fewer than MIN_OBSERVATIONS rows were
    valid), the number of valid rows, and the residual standard deviation.
    """
    rows = len(y)
    design = np.column_stack([np.ones(rows), x])
    design = np.where(valid[:, None], design, 0.0)
    target = np.where(valid, y, 0.0)
    columns = design.shape[1]

    def cumulative(values: np.ndarray) -> np.ndarray:
        return np.concatenate([np.zeros((1, *values.shape[1:])), np.cumsum(values, axis=0)])

    xx = cumulative(np.einsum("ti,tj->tij", design, design))
    xy = cumulative(design * target[:, None])
    yy = cumulative(target * target)
    positions = np.arange(rows)
    high = np.clip(positions - WINDOW_END + 1, 0, rows)
    low = np.clip(positions - WINDOW_START, 0, rows)
    window_xx = xx[high] - xx[low]
    window_xy = xy[high] - xy[low]
    window_yy = yy[high] - yy[low]
    observations = np.rint(window_xx[:, 0, 0]).astype(np.int64)
    coefficients = np.full((rows, columns), np.nan)
    residual_sd = np.full(rows, np.nan)
    enough = observations >= MIN_OBSERVATIONS
    if enough.any():
        solved = np.linalg.solve(window_xx[enough], window_xy[enough][..., None])[..., 0]
        coefficients[enough] = solved
        explained = np.einsum("ti,ti->t", solved, window_xy[enough])
        variance = (window_yy[enough] - explained) / (observations[enough] - columns)
        residual_sd[enough] = np.sqrt(np.clip(variance, 0.0, None))
    return coefficients, observations, residual_sd


def _span(values: np.ndarray, gap: np.ndarray) -> np.ndarray:
    """Compound one-session returns over each row's session and the `gap` sessions before it."""
    growth = np.concatenate([[0.0], np.cumsum(np.log1p(np.nan_to_num(values)))])
    missing = np.concatenate([[0], np.cumsum(np.isnan(values))])
    ends = np.arange(1, len(values) + 1)
    starts = np.clip(ends - 1 - gap, 0, None)
    compounded = np.expm1(growth[ends] - growth[starts])
    return np.where(missing[ends] - missing[starts] > 0, np.nan, compounded)


def security_abnormal_returns(panel: pl.DataFrame) -> pl.DataFrame:
    """One security on a dense grid of consecutive sessions, with market and factor columns."""
    ret = panel.get_column("ret").to_numpy(allow_copy=True).astype(float)
    gap = panel.get_column("gap").fill_null(0).to_numpy().astype(np.int64)
    market = panel.get_column("market").to_numpy(allow_copy=True).astype(float)
    rf = panel.get_column("rf").to_numpy(allow_copy=True).astype(float)
    factors = np.column_stack(
        [panel.get_column(name).to_numpy(allow_copy=True).astype(float) for name in FACTORS]
    )
    traded = ~np.isnan(ret)
    lagged = np.concatenate([[np.nan], market[:-1]])
    lead = np.concatenate([market[1:], [np.nan]])
    dimson = np.column_stack([lagged, market, lead])
    one_session = traded & (gap == 0)
    market_valid = one_session & ~np.isnan(dimson).any(axis=1)
    beta_terms, observations, residual_sd = rolling_ols(
        np.nan_to_num(ret), np.nan_to_num(dimson), market_valid
    )
    alpha, beta = beta_terms[:, 0], beta_terms[:, 1:].sum(axis=1)
    sessions = gap + 1
    market_span = _span(market, gap)
    ar_market = ret - alpha * sessions - beta * market_span

    excess = ret - _span(rf, gap)
    factor_valid = one_session & ~np.isnan(factors).any(axis=1) & ~np.isnan(rf)
    loadings, _, _ = rolling_ols(np.nan_to_num(excess), np.nan_to_num(factors), factor_valid)
    factor_span = np.column_stack([_span(factors[:, i], gap) for i in range(len(FACTORS))])
    expected = loadings[:, 0] * sessions + np.einsum("ti,ti->t", loadings[:, 1:], factor_span)
    ar_factors = excess - expected
    return pl.DataFrame(
        {
            "security": panel.get_column("security"),
            "session": panel.get_column("session"),
            "ret": ret,
            "market_ret": market_span,
            "alpha": alpha,
            "beta": beta,
            "idiosyncratic_vol": residual_sd,
            "observations": observations.astype(np.int32),
            "ar_market": ar_market,
            "ar_factors": ar_factors,
        },
        nan_to_null=True,
    ).filter(pl.col("ret").is_not_null())


def abnormal_returns(
    returns: pl.DataFrame, market: pl.DataFrame, factors: pl.DataFrame, sessions: pl.DataFrame
) -> pl.DataFrame:
    """Abnormal returns of every security in `returns` (security, session, ret, gap).

    `market` holds the market's one-session return per session, `factors` the daily factor
    returns and risk-free rate by date.
    """
    grid = with_ordinals(sessions.select("session"), sessions, "session").select(
        "session", pl.col("session_ordinal").alias("ordinal")
    )
    benchmark = grid.join(market, on="session", how="left").join(
        factors.rename({"date": "session"}), on="session", how="left"
    )
    frames = []
    by_security = returns.join(grid, on="session").partition_by("security", as_dict=True)
    for (security,), own in by_security.items():
        first, last = own.get_column("ordinal").min(), own.get_column("ordinal").max()
        panel = (
            benchmark.filter(pl.col("ordinal").is_between(first, last))
            .join(own.select("session", "ret", "gap"), on="session", how="left")
            .with_columns(pl.lit(security, pl.String).alias("security"))
            .sort("ordinal")
        )
        frames.append(security_abnormal_returns(panel))
    if not frames:
        return pl.DataFrame(schema=ABNORMAL_RETURNS_SCHEMA)
    return pl.concat(frames).cast(pl.Schema(ABNORMAL_RETURNS_SCHEMA)).sort("security", "session")


def _abnormal_returns(context: Context, _: str) -> pl.DataFrame:
    securities = context.tables.read("securities")
    market_security = securities.filter(pl.col("is_market")).get_column("security").unique()
    returns = (
        context.tables.read("daily_returns")
        .filter(~pl.col("suspect"))
        .select("security", "session", "ret", "gap")
    )
    market = returns.filter(
        pl.col("security").is_in(market_security.implode()), pl.col("gap") == 0
    ).select("session", pl.col("ret").alias("market"))
    factors = context.tables.read("french_factors").select("date", "rf", *FACTORS)
    return abnormal_returns(returns, market, factors, context.tables.read("sessions"))


ABNORMAL_RETURNS = Step(
    name="abnormal_returns",
    version="2",
    compute=_abnormal_returns,
    partitions=lambda _: ["all"],
    inputs=("daily_returns", "securities", "french_factors", "sessions"),
    checks=(
        checks.schema(ABNORMAL_RETURNS_SCHEMA),
        checks.not_null("security", "session", "ret", "observations"),
        checks.unique("security", "session"),
    ),
)

STEPS = (ABNORMAL_RETURNS,)
