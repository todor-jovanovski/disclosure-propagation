"""Total daily returns of each security from raw closes and its own corporate actions (spec 4.3).

The return from the previous traded session's close adds back what each share received in between:

    ret = (close * split_factor + dividend + spin_off_value) / previous_close - 1

Corporate actions are matched to the security that held their symbol on their date, as resolved by
the `securities` step, not to whatever traded under the symbol, which is what Alpaca's own adjusted
bars get wrong. Bars without volume carry no trade and are skipped, so a return can span several
sessions (`gap` counts the skipped ones). A spin-off whose new shares have no price leaves that
session's return unknown rather than wrong. A move of more than 50% that the next session reverses
to within 10% is most likely a bad print, so both sessions are marked `suspect`.
"""

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.securities import with_ordinals

SPLIT_KINDS = ("forward_split", "reverse_split")
STOCK_DIVIDEND = "stock_dividend"
CASH_DIVIDEND = "cash_dividend"
SPIN_OFF = "spin_off"
# A one-session move this large that the next session undoes to within REVERSAL is a bad print.
SPIKE = 0.5
REVERSAL = 0.1

DAILY_RETURNS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "session": pl.Date(),
    "symbol": pl.String(),
    "close": pl.Float64(),
    "volume": pl.Int64(),
    "gap": pl.Int32(),
    "split_factor": pl.Float64(),
    "dividend": pl.Float64(),
    "spin_off_value": pl.Float64(),
    "ret": pl.Float64(),
    "suspect": pl.Boolean(),
}


def assign_actions(
    actions: pl.DataFrame, intervals: pl.DataFrame, traded: pl.DataFrame
) -> pl.DataFrame:
    """Match actions to the security holding their symbol, at its first trade on or after them.

    An action dated on the day its security changes symbol is listed under the old one (Cryptyde's
    1-for-50 reverse split as TYDE on the day it began trading as OCTO), so it belongs to the
    security that held the symbol until then, unless another holds the symbol that day.
    """
    held = pl.col("valid_to").is_null() | (pl.col("effective_date") < pl.col("valid_to"))
    candidates = actions.join(
        intervals.select("security", "symbol", "valid_from", "valid_to"), on="symbol"
    ).filter(
        pl.col("effective_date") >= pl.col("valid_from"),
        held | (pl.col("effective_date") == pl.col("valid_to")),
    )
    holding = candidates.filter(held)
    renamed = candidates.filter(~held).join(holding.select("id"), on="id", how="anti")
    matched = pl.concat([holding, renamed]).drop("valid_from", "valid_to")
    sessions = traded.select("security", pl.col("session").alias("effective_date"), "session")
    return (
        matched.sort("effective_date")
        .join_asof(
            sessions.sort("effective_date"),
            on="effective_date",
            by="security",
            strategy="forward",
            check_sortedness=False,
        )
        .filter(pl.col("session").is_not_null())
    )


def spin_off_values(
    spin_offs: pl.DataFrame, intervals: pl.DataFrame, traded: pl.DataFrame
) -> pl.DataFrame:
    """The value per source share of each spin-off: new shares per share times their first close."""
    new_security = (
        spin_offs.join(
            intervals.select(
                pl.col("security").alias("new_security"),
                pl.col("symbol").alias("new_symbol"),
                "valid_from",
                "valid_to",
            ),
            on="new_symbol",
        )
        .filter(
            pl.col("effective_date") >= pl.col("valid_from"),
            pl.col("valid_to").is_null() | (pl.col("effective_date") < pl.col("valid_to")),
        )
        .select("id", "new_security")
    )
    first_close = traded.select(
        pl.col("security").alias("new_security"),
        pl.col("session").alias("effective_date"),
        pl.col("close").alias("new_close"),
    ).sort("effective_date")
    priced = (
        spin_offs.join(new_security, on="id", how="left")
        .sort("effective_date")
        .join_asof(
            first_close,
            on="effective_date",
            by="new_security",
            strategy="forward",
            check_sortedness=False,
        )
    )
    return priced.select(
        "security",
        "session",
        (pl.col("new_rate") / pl.col("old_rate") * pl.col("new_close")).alias("value"),
    )


def daily_returns(
    traded: pl.DataFrame, intervals: pl.DataFrame, actions: pl.DataFrame, sessions: pl.DataFrame
) -> pl.DataFrame:
    """Returns of every security from its traded bars (security, session, close, volume)."""
    traded = with_ordinals(traded, sessions, "session").sort("security", "session")
    assigned = assign_actions(actions, intervals, traded)
    factors = (
        assigned.filter(pl.col("kind").is_in([*SPLIT_KINDS, STOCK_DIVIDEND]))
        .with_columns(
            pl.when(pl.col("kind") == STOCK_DIVIDEND)
            .then(pl.col("rate"))
            .otherwise(pl.col("new_rate") / pl.col("old_rate"))
            .alias("factor")
        )
        .group_by("security", "session")
        .agg(pl.col("factor").product().alias("split_factor"))
    )
    dividends = (
        assigned.filter(pl.col("kind") == CASH_DIVIDEND)
        .group_by("security", "session")
        .agg(pl.col("rate").sum().alias("dividend"))
    )
    spin_offs = (
        spin_off_values(assigned.filter(pl.col("kind") == SPIN_OFF), intervals, traded)
        .group_by("security", "session")
        # A sum over any unknown value stays unknown.
        .agg(
            pl.when(pl.col("value").null_count() == 0)
            .then(pl.col("value").sum())
            .alias("spin_off_value"),
            pl.lit(True).alias("has_spin_off"),
        )
    )
    symbols = intervals.select("security", pl.col("valid_from").alias("session"), "symbol").sort(
        "session"
    )
    return (
        traded.join(factors, on=["security", "session"], how="left")
        .join(dividends, on=["security", "session"], how="left")
        .join(spin_offs, on=["security", "session"], how="left")
        .sort("session")
        .join_asof(symbols, on="session", by="security", check_sortedness=False)
        .sort("security", "session")
        .with_columns(
            (pl.col("session_ordinal").diff().over("security") - 1).cast(pl.Int32).alias("gap"),
            pl.col("split_factor").fill_null(1.0),
            pl.col("dividend").fill_null(0.0),
            pl.when(pl.col("has_spin_off").is_null())
            .then(0.0)
            .otherwise(pl.col("spin_off_value"))
            .alias("spin_off_value"),
            pl.col("close").shift(1).over("security").alias("previous_close"),
        )
        .with_columns(
            (
                (
                    pl.col("close") * pl.col("split_factor")
                    + pl.col("dividend")
                    + pl.col("spin_off_value")
                )
                / pl.col("previous_close")
                - 1
            ).alias("ret")
        )
        .with_columns(
            (
                (pl.col("ret").abs() > SPIKE)
                & (
                    ((1 + pl.col("ret")) * (1 + pl.col("ret").shift(-1).over("security")) - 1).abs()
                    < REVERSAL
                )
            )
            .fill_null(False)
            .alias("spike")
        )
        .with_columns(
            (pl.col("spike") | pl.col("spike").shift(1).over("security").fill_null(False)).alias(
                "suspect"
            )
        )
        .select(DAILY_RETURNS_SCHEMA.keys())
        .cast(pl.Schema(DAILY_RETURNS_SCHEMA))
    )


def _daily_returns(context: Context, _: str) -> pl.DataFrame:
    securities = context.tables.read("securities")
    sessions = context.tables.read("sessions")
    representatives = securities.select(
        "security", "query_symbol", "query_asof", "first_session", "last_session"
    ).unique()
    traded = (
        pl.scan_parquet(context.tables.glob("daily_bars"))
        .join(
            representatives.lazy(),
            left_on=["symbol", "asof"],
            right_on=["query_symbol", "query_asof"],
        )
        .filter(
            pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")),
            pl.col("volume") > 0,
        )
        .select("security", "session", "close", "volume")
        .collect()
    )
    off_calendar = traded.join(sessions.select("session"), on="session", how="anti")
    if off_calendar.height:
        raise RuntimeError(f"{off_calendar.height} bars fall outside NYSE sessions")
    actions = context.tables.read("corporate_actions").filter(
        pl.col("kind").is_in([*SPLIT_KINDS, STOCK_DIVIDEND, CASH_DIVIDEND, SPIN_OFF])
    )
    intervals = securities.select("security", "symbol", "valid_from", "valid_to")
    return daily_returns(traded, intervals, actions, sessions).sort("security", "session")


DAILY_RETURNS = Step(
    name="daily_returns",
    version="3",
    compute=_daily_returns,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "securities", "corporate_actions", "sessions"),
    checks=(
        checks.schema(DAILY_RETURNS_SCHEMA),
        checks.not_null("security", "session", "symbol", "close", "volume"),
        checks.unique("security", "session"),
        checks.in_range("close", 0.0),
    ),
)

STEPS = (DAILY_RETURNS,)
