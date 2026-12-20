"""Daily prices from Alpaca: raw bars per ticker-map query, and every corporate action.

Each common-equity symbol in the ticker map is queried with `asof` set to its `valid_on` date, so
Alpaca returns the whole history of the security that held the symbol then, across renames. Each
of these symbols, and each symbol of Alpaca's corporate actions, is also queried without symbol
mapping, which returns only the sessions traded under the symbol itself and so dates every ticker
change exactly (the securities step). Bars are partitioned by the symbol's first letter, so a
failed fetch costs one letter, not the run.

A partition is fetched whole once; a forced run then fetches only the sessions after each query's
latest bar, for the queries still trading, which is how the live loop adds the last session every
night (spec 15). Raw bars are never adjusted, so the result equals a whole fetch, except that a
security silent for longer than `STOPPED_AFTER` is taken to have stopped trading; removing the
partition fetches it whole again. A symbol's own bars are brought forward from the partition's
latest session for every symbol, since another security can take up a symbol after any silence,
and fetched whole for a symbol without bars.
"""

import logging
import string
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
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
# A query without a bar this long before the last session has stopped trading.
STOPPED_AFTER = timedelta(days=30)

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


def planned_fetches(queries: pl.DataFrame, previous: pl.DataFrame, end: date) -> pl.DataFrame:
    """Each query's first session to fetch: the first of all for a query never fetched, else the
    day after its latest bar, for queries still trading and not yet current."""
    latest = previous.group_by("asof", "symbol").agg(pl.col("session").max().alias("latest"))
    return (
        queries.join(latest, on=["asof", "symbol"], how="left")
        .filter(pl.col("latest").is_null() | (pl.col("latest") >= end - STOPPED_AFTER))
        .with_columns(
            pl.when(pl.col("latest").is_null())
            .then(pl.lit(FIRST_BAR_DATE))
            .otherwise(pl.col("latest") + timedelta(days=1))
            .alias("start")
        )
        .filter(pl.col("start") <= end)
        .select("asof", "symbol", "start")
    )


def _fetch_bars(context: Context, partition: str, planned: pl.DataFrame, end: date) -> pl.DataFrame:
    tasks = [
        (asof, start, list(chunk))
        for (asof, start), group in planned.group_by("asof", "start", maintain_order=True)
        for chunk in batched(group.get_column("symbol").to_list(), SYMBOLS_PER_REQUEST)
    ]
    client = alpaca_client(context)

    def fetch(task: tuple[date, date, list[str]]) -> pl.DataFrame:
        asof, start, symbols = task
        bars = client.daily_bars(symbols, start, end, asof)
        return bars.select(pl.lit(asof, pl.Date).alias("asof"), pl.all())

    frames: list[pl.DataFrame] = []
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        for done, frame in enumerate(pool.map(fetch, tasks), 1):
            frames.append(frame)
            if done % 200 == 0:
                log.info("bars %s: %d of %d requests", partition, done, len(tasks))
    if not frames:
        return pl.DataFrame(schema=DAILY_BARS_TABLE_SCHEMA)
    return pl.concat(frames)


def _daily_bars(context: Context, partition: str) -> pl.DataFrame:
    end = last_complete_session(context.tables.read("sessions"), datetime.now(UTC))
    queries = bar_queries(context.tables.read("listings"), end).filter(
        pl.col("symbol").str.starts_with(partition)
    )
    previous = (
        context.tables.read("daily_bars", [partition])
        if context.tables.exists("daily_bars", partition)
        else pl.DataFrame(schema=DAILY_BARS_TABLE_SCHEMA)
    )
    # Bars of queries no longer asked, such as the market ETF's as of an earlier session, go.
    kept = previous.join(queries.select("asof", "symbol"), on=["asof", "symbol"], how="semi")
    fetched = _fetch_bars(context, partition, planned_fetches(queries, kept, end), end)
    return (
        pl.concat([kept, fetched.select(kept.columns)])
        .unique(["asof", "symbol", "session"], keep="last", maintain_order=True)
        .sort("symbol", "asof", "session")
    )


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


def planned_symbol_fetches(
    symbols: Sequence[str], previous: pl.DataFrame, end: date
) -> list[tuple[date, list[str]]]:
    """Each symbol's first session to fetch, with the symbols that share it: every session for a
    symbol without bars, else the sessions after the partition's latest bar."""
    latest = previous.get_column("session").max()
    with_bars = set(previous.get_column("symbol").unique().to_list())
    planned = [(FIRST_BAR_DATE, [symbol for symbol in symbols if symbol not in with_bars])]
    if isinstance(latest, date):
        planned.append(
            (latest + timedelta(days=1), [symbol for symbol in symbols if symbol in with_bars])
        )
    return [(start, chunk) for start, chunk in planned if chunk and start <= end]


def _symbol_bars(context: Context, partition: str) -> pl.DataFrame:
    end = last_complete_session(context.tables.read("sessions"), datetime.now(UTC))
    symbols = [
        symbol
        for symbol in symbol_queries(
            context.tables.read("listings"), context.tables.read("corporate_actions")
        )
        if symbol.startswith(partition)
    ]
    previous = (
        context.tables.read("symbol_bars", [partition])
        if context.tables.exists("symbol_bars", partition)
        else pl.DataFrame(schema=DAILY_BARS_SCHEMA)
    )
    tasks = [
        (start, list(chunk))
        for start, planned in planned_symbol_fetches(symbols, previous, end)
        for chunk in batched(planned, SYMBOLS_PER_REQUEST)
    ]
    client = alpaca_client(context)

    def fetch(task: tuple[date, list[str]]) -> pl.DataFrame:
        start, chunk = task
        # Placeholder bars without trades carry a delisted symbol's last close for years.
        return client.daily_bars(chunk, start, end, None).filter(pl.col("volume") > 0)

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        frames = [previous, *pool.map(fetch, tasks)]
    return (
        pl.concat([frame.select(DAILY_BARS_SCHEMA.keys()) for frame in frames])
        .unique(["symbol", "session"], keep="last", maintain_order=True)
        .sort("symbol", "session")
    )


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
    # Volatile: fetched whole once, then a forced run adds the sessions since; the inputs only
    # order the run.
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
    # Volatile like the bars: fetched whole once, then a forced run adds the sessions since.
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
