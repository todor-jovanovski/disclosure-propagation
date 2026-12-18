"""Daily prices from Alpaca: raw bars per ticker-map query, and every corporate action.

Each common-equity symbol in the ticker map is queried with `asof` set to its `valid_on` date, so
Alpaca returns the whole history of the security that held the symbol then, across renames. Each
of these symbols, and each symbol of Alpaca's corporate actions, is also queried without symbol
mapping, which returns only the sessions traded under the symbol itself and so dates every ticker
change exactly (the securities step). Bars are partitioned by the symbol's first letter, so a
failed fetch costs one letter, not the run.
"""

import logging
import string
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from itertools import batched
from zoneinfo import ZoneInfo

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step, today
from disprop.sources.alpaca import (
    ASSETS_SCHEMA,
    CORPORATE_ACTIONS_SCHEMA,
    DAILY_BARS_SCHEMA,
    AlpacaClient,
)
from disprop.steps.listings import normalize_symbol

log = logging.getLogger(__name__)

FIRST_BAR_DATE = date(2016, 1, 1)
MARKET_SYMBOL = "SPY"
SYMBOLS_PER_REQUEST = 100
# Letters, with a class or series after a dot (BRK.B, ARNC.WI).
SYMBOL = r"^[A-Z]+(\.[A-Z]+)?$"
FETCH_WORKERS = 4
EASTERN = ZoneInfo("America/New_York")

DAILY_BARS_TABLE_SCHEMA: dict[str, pl.DataType] = {"asof": pl.Date(), **DAILY_BARS_SCHEMA}
# Alpaca's asset list on the day it was fetched, with symbols written as the ticker map writes them.
ALPACA_ASSETS_SCHEMA: dict[str, pl.DataType] = {"snapshot": pl.Date(), **ASSETS_SCHEMA}


def alpaca_client(context: Context) -> AlpacaClient:
    key_id, secret = context.settings.alpaca_key_id, context.settings.alpaca_secret_key
    if key_id is None or secret is None:
        raise RuntimeError("set DISPROP_ALPACA_KEY_ID and DISPROP_ALPACA_SECRET_KEY in .env")
    return AlpacaClient(context.http, key_id.get_secret_value(), secret.get_secret_value())


def last_complete_session(sessions: pl.DataFrame, now: datetime) -> date:
    """The latest session before today's in Eastern time, whose daily bar is final."""
    today = now.astimezone(EASTERN).date()
    latest = sessions.filter(pl.col("session") < today).get_column("session").max()
    if not isinstance(latest, date):
        raise RuntimeError("the sessions table has no session before today")
    return latest


def bar_queries(listings: pl.DataFrame, end: date) -> pl.DataFrame:
    """One query per symbol and validity date, plus the market ETF as of the last session."""
    market = pl.DataFrame({"symbol": [MARKET_SYMBOL], "asof": [end]})
    return (
        pl.concat([listings.select("symbol", pl.col("valid_on").alias("asof")), market])
        .unique()
        .sort("asof", "symbol")
    )


def _letters(_: Context) -> list[str]:
    return list(string.ascii_uppercase)


def _daily_bars(context: Context, partition: str) -> pl.DataFrame:
    end = last_complete_session(context.tables.read("sessions"), datetime.now(UTC))
    queries = bar_queries(context.tables.read("listings"), end).filter(
        pl.col("symbol").str.starts_with(partition)
    )
    tasks = [
        (asof, list(chunk))
        for (asof,), group in queries.group_by("asof", maintain_order=True)
        for chunk in batched(group.get_column("symbol").to_list(), SYMBOLS_PER_REQUEST)
    ]
    client = alpaca_client(context)

    def fetch(task: tuple[date, list[str]]) -> pl.DataFrame:
        asof, symbols = task
        bars = client.daily_bars(symbols, FIRST_BAR_DATE, end, asof)
        return bars.select(pl.lit(asof, pl.Date).alias("asof"), pl.all())

    frames: list[pl.DataFrame] = []
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        for done, frame in enumerate(pool.map(fetch, tasks), 1):
            frames.append(frame)
            if done % 200 == 0:
                log.info("bars %s: %d of %d requests", partition, done, len(tasks))
    if not frames:
        return pl.DataFrame(schema=DAILY_BARS_TABLE_SCHEMA)
    return pl.concat(frames).sort("symbol", "asof", "session")


def symbol_queries(listings: pl.DataFrame, actions: pl.DataFrame) -> list[str]:
    """Every symbol of the ticker map and of Alpaca's corporate actions, the market ETF's among
    them, so that each action's symbol is dated wherever it traded.

    Actions also record CUSIP-like placeholders (032ESC014, XZW0), which the bars API refuses.
    """
    symbols = pl.concat(
        [
            listings.get_column("symbol"),
            actions.get_column("symbol"),
            actions.get_column("new_symbol"),
            pl.Series([MARKET_SYMBOL]),
        ]
    )
    symbols = symbols.drop_nulls()
    return sorted(set(symbols.filter(symbols.str.contains(SYMBOL)).to_list()))


def _symbol_bars(context: Context, partition: str) -> pl.DataFrame:
    end = last_complete_session(context.tables.read("sessions"), datetime.now(UTC))
    symbols = [
        symbol
        for symbol in symbol_queries(
            context.tables.read("listings"), context.tables.read("corporate_actions")
        )
        if symbol.startswith(partition)
    ]
    client = alpaca_client(context)

    def fetch(chunk: tuple[str, ...]) -> pl.DataFrame:
        # Placeholder bars without trades carry a delisted symbol's last close for years.
        return client.daily_bars(chunk, FIRST_BAR_DATE, end, None).filter(pl.col("volume") > 0)

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        frames = list(pool.map(fetch, batched(symbols, SYMBOLS_PER_REQUEST)))
    if not frames:
        return pl.DataFrame(schema=DAILY_BARS_SCHEMA)
    return pl.concat(frames).sort("symbol", "session")


def _years(_: Context) -> list[str]:
    return [str(year) for year in range(FIRST_BAR_DATE.year, datetime.now(UTC).year + 1)]


def _corporate_actions(context: Context, partition: str) -> pl.DataFrame:
    year = int(partition)
    actions = alpaca_client(context).corporate_actions(date(year, 1, 1), date(year, 12, 31))
    return actions.unique("id", keep="first").sort("effective_date", "kind", "symbol", "id")


def _alpaca_assets(context: Context, partition: str) -> pl.DataFrame:
    return (
        alpaca_client(context)
        .assets()
        .with_columns(
            pl.lit(date.fromisoformat(partition)).alias("snapshot"),
            pl.col("symbol").map_elements(normalize_symbol, return_dtype=pl.String),
        )
        .select(ALPACA_ASSETS_SCHEMA.keys())
        .sort("symbol", "status", "id")
    )


DAILY_BARS = Step(
    name="daily_bars",
    version="1",
    compute=_daily_bars,
    partitions=_letters,
    # Volatile: fetched once and refreshed with --force; the inputs only order the run.
    inputs=("listings", "sessions"),
    volatile=True,
    checks=(
        checks.schema(DAILY_BARS_TABLE_SCHEMA),
        checks.not_null("asof", "symbol", "session", "close"),
        checks.unique("asof", "symbol", "session"),
    ),
)

SYMBOL_BARS = Step(
    name="symbol_bars",
    version="1",
    compute=_symbol_bars,
    partitions=_letters,
    # Volatile like the bars: fetched once and refreshed with --force.
    inputs=("listings", "corporate_actions", "sessions"),
    volatile=True,
    checks=(
        checks.schema(DAILY_BARS_SCHEMA),
        checks.not_null("symbol", "session", "close", "volume"),
        checks.unique("symbol", "session"),
    ),
)

CORPORATE_ACTIONS = Step(
    name="corporate_actions",
    version="1",
    compute=_corporate_actions,
    partitions=_years,
    volatile=True,
    checks=(
        checks.schema(CORPORATE_ACTIONS_SCHEMA),
        checks.not_null("id", "kind", "effective_date"),
        checks.unique("id"),
    ),
)

ALPACA_ASSETS = Step(
    name="alpaca_assets",
    version="1",
    compute=_alpaca_assets,
    partitions=today,
    volatile=True,
    checks=(
        checks.schema(ALPACA_ASSETS_SCHEMA),
        checks.not_null("snapshot", "id", "symbol", "status"),
        checks.unique("id"),
    ),
)

STEPS = (DAILY_BARS, CORPORATE_ACTIONS, SYMBOL_BARS, ALPACA_ASSETS)
