"""The Context feeds of upcoming releases (spec 3.1, 16.1), one partition per day fetched.

`earnings_dates` holds each day's calendar of the coming four weeks with consensus estimates, by
company; `option_moves` the Implied moves of the companies expected to report in the coming week.
Both are known when fetched, so a replay before the first day shows neither. No model reads them.
"""

from datetime import UTC, datetime, timedelta

import polars as pl

from disprop import checks
from disprop.implied_moves import IMPLIED_MOVES_SCHEMA, implied_move
from disprop.pipeline import Context, Step
from disprop.sources.calendars import EARNINGS_DATES_SCHEMA, earnings_dates
from disprop.steps.live import eastern_today
from disprop.steps.prices import alpaca_client

UPCOMING_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    **EARNINGS_DATES_SCHEMA,
    "known_at": pl.Datetime("us", "UTC"),
}
# Implied moves are fetched for releases this close, whose first expiry prices little else.
WEEK = timedelta(days=7)
# How far past the release an expiry is looked for, and how far from the price a strike.
EXPIRIES = timedelta(days=35)
STRIKES = 0.08


def _latest_companies(context: Context) -> pl.DataFrame:
    """The Universe at its latest session: each company's symbol and close."""
    universe = context.tables.read(
        "universe", columns=("session", "cik", "symbol", "close", "in_universe")
    )
    latest = universe.get_column("session").max()
    return universe.filter(pl.col("session") == latest, pl.col("in_universe")).select(
        "cik", "symbol", "close"
    )


def _earnings_dates(context: Context, partition: str) -> pl.DataFrame:
    settings = context.settings
    keys = [
        key.get_secret_value() if key else None
        for key in (settings.finnhub_key, settings.alpha_vantage_key)
    ]
    if not any(keys):
        return pl.DataFrame(schema=UPCOMING_SCHEMA)
    found = earnings_dates(context.http, datetime.fromisoformat(partition).date(), *keys)
    companies = _latest_companies(context).with_columns(
        # The feeds write a share class with a dash or a dot.
        pl.col("symbol").str.replace_all(r"[.\-/]", "").alias("_key")
    )
    return (
        found.with_columns(pl.col("symbol").str.replace_all(r"[.\-/]", "").alias("_key"))
        .join(companies.select("cik", "_key"), on="_key")
        .with_columns(pl.lit(datetime.now(UTC)).alias("known_at"))
        .select(UPCOMING_SCHEMA.keys())
        .cast(pl.Schema(UPCOMING_SCHEMA))
        .sort("release_date", "cik")
        .unique(["cik", "release_date"], keep="first", maintain_order=True)
    )


def _option_moves(context: Context, partition: str) -> pl.DataFrame:
    today = datetime.fromisoformat(partition).date()
    due = (
        context.tables.read("earnings_dates", [partition])
        .filter(pl.col("release_date").is_between(today, today + WEEK))
        .select("cik", "release_date")
        .join(_latest_companies(context), on="cik")
    )
    client = alpaca_client(context) if due.height else None
    rows = []
    for cik, release, symbol, price in due.select(
        "cik", "release_date", "symbol", "close"
    ).iter_rows():
        assert client is not None
        snapshots = client.option_snapshots(
            symbol,
            (release, release + EXPIRIES),
            (price * (1 - STRIKES), price * (1 + STRIKES)),
        )
        found = implied_move(snapshots, price, release)
        if found is not None:
            expiry, strike, move = found
            rows.append(
                {
                    "cik": cik,
                    "symbol": symbol,
                    "release_date": release,
                    "expiry": expiry,
                    "strike": strike,
                    "price": price,
                    "implied_move": move,
                    "known_at": datetime.now(UTC),
                }
            )
    return pl.DataFrame(rows, schema=IMPLIED_MOVES_SCHEMA)


def _days(context: Context) -> list[str]:
    """Every day fetched, and today."""
    fetched = context.tables.partitions("earnings_dates")
    return sorted({*fetched, eastern_today(datetime.now(UTC)).isoformat()})


EARNINGS_DATES = Step(
    name="earnings_dates",
    version="1",
    compute=_earnings_dates,
    partitions=_days,
    volatile=True,
    inputs=("universe",),
    checks=(
        checks.schema(UPCOMING_SCHEMA),
        checks.not_null("cik", "symbol", "release_date", "known_at"),
        checks.unique("cik", "release_date"),
    ),
)
OPTION_MOVES = Step(
    name="option_moves",
    version="1",
    compute=_option_moves,
    partitions=_days,
    volatile=True,
    inputs=("earnings_dates", "universe"),
    checks=(
        checks.schema(IMPLIED_MOVES_SCHEMA),
        checks.not_null("cik", "release_date", "implied_move"),
        checks.unique("cik", "release_date"),
        checks.in_range("implied_move", 0.0, 2.0),
    ),
)

STEPS = (EARNINGS_DATES, OPTION_MOVES)
