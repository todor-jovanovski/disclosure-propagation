"""Securities behind the ticker map's price queries, and the companies that issued them.

A query, a symbol resolved at its `valid_on` date, returns the whole history of one security, so
identical histories are one security, whichever of its symbols found it (FB and META). A history
can run past the security's delisting: under SHLD, Sears Holdings' series carries zero-volume
placeholder bars for two years and then the trades of an unrelated fund that took the symbol.
Histories are therefore split into trading segments wherever more than ten sessions pass without a
trade, and a query keeps the segment around its date. A query is kept only if its company filed
with the SEC while the segment traded. A security's symbol on each date comes from its queries and
Alpaca's name changes, so a corporate action is matched to the security that held its symbol then.
"""

import hashlib
from datetime import date
from typing import NamedTuple

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.prices import MARKET_SYMBOL

# A trading segment ends when more sessions than this pass without a trade.
MAX_IDLE_SESSIONS = 10
# How far a query's date may lie outside its segment: SEC adds new symbols to its ticker file
# within weeks, and a stale capture can list a symbol long after it stopped trading.
QUERY_SLACK_SESSIONS = 25
# A company must have filed within this many days of its security's trading segment.
FILING_SLACK_DAYS = 92

OWNERS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "symbol": pl.String(),
    "asof": pl.Date(),
    "valid_on_basis": pl.String(),
    "security": pl.String(),
    "status": pl.String(),
}

SECURITIES_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "symbol": pl.String(),
    "valid_from": pl.Date(),
    "valid_to": pl.Date(),
    "first_session": pl.Date(),
    "last_session": pl.Date(),
    "query_symbol": pl.String(),
    "query_asof": pl.Date(),
    "is_market": pl.Boolean(),
}


def _key(first: date, last: date, bars: int, close_sum: float, volume_sum: int) -> str:
    text = f"{first}|{last}|{bars}|{close_sum:.4f}|{volume_sum}"
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def series_keys(bars: pl.LazyFrame) -> pl.DataFrame:
    """Identify each query's history by its span and sums, identical for one security."""
    return (
        bars.group_by("symbol", "asof")
        .agg(
            pl.col("session").min().alias("first"),
            pl.col("session").max().alias("last"),
            pl.len().alias("bars"),
            pl.col("close").sum().round(4).alias("close_sum"),
            pl.col("volume").sum().alias("volume_sum"),
        )
        .collect()
        .with_columns(
            pl.struct("first", "last", "bars", "close_sum", "volume_sum")
            .map_elements(lambda row: _key(**row), return_dtype=pl.String)
            .alias("key")
        )
        .select("symbol", "asof", "key")
        .sort("key", "asof", "symbol")
    )


def with_ordinals(frame: pl.DataFrame, sessions: pl.DataFrame, column: str) -> pl.DataFrame:
    """Add the ordinal of the session on or after `column` as `<column>_ordinal`."""
    lookup = (
        sessions.select("session")
        .sort("session")
        .with_row_index("ordinal")
        .select(pl.col("session").alias(column), pl.col("ordinal").cast(pl.Int64))
        .rename({"ordinal": f"{column}_ordinal"})
    )
    return frame.sort(column).join_asof(lookup, on=column, strategy="forward")


def trading_segments(bars: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Split each key's traded bars wherever more than MAX_IDLE_SESSIONS pass without a trade."""
    traded = with_ordinals(
        bars.filter(pl.col("volume") > 0).select("key", "session"), sessions, "session"
    ).sort("key", "session")
    return (
        traded.with_columns(
            (pl.col("session_ordinal").diff().over("key").fill_null(1) > MAX_IDLE_SESSIONS + 1)
            .cum_sum()
            .over("key")
            .alias("segment")
        )
        .group_by("key", "segment")
        .agg(
            pl.col("session").min().alias("first_session"),
            pl.col("session").max().alias("last_session"),
            pl.col("session_ordinal").min().alias("first_ordinal"),
            pl.col("session_ordinal").max().alias("last_ordinal"),
        )
        .with_columns(
            pl.format("{}.{}", pl.col("key"), pl.col("segment")).alias("security"),
        )
        .sort("key", "segment")
    )


def match_queries(
    queries: pl.DataFrame,
    keys: pl.DataFrame,
    segments: pl.DataFrame,
    sessions: pl.DataFrame,
    filings: pl.DataFrame,
) -> pl.DataFrame:
    """Assign each (cik, symbol, asof) query to the trading segment around its date, if valid.

    A segment is plausible if the query's date lies within QUERY_SLACK_SESSIONS of it, or anywhere
    after it for a stale capture. Among plausible segments during which the company filed, the
    one containing the date wins, then for a stale capture the nearest one before the date, then
    the nearest one.
    """
    query = ["cik", "symbol", "asof"]
    located = with_ordinals(queries.join(keys, on=["symbol", "asof"], how="left"), sessions, "asof")
    # Sessions from the segment to the query's date: negative before it, positive after it.
    distance = (
        pl.when(pl.col("asof_ordinal") < pl.col("first_ordinal"))
        .then(pl.col("asof_ordinal") - pl.col("first_ordinal"))
        .when(pl.col("asof_ordinal") > pl.col("last_ordinal"))
        .then(pl.col("asof_ordinal") - pl.col("last_ordinal"))
        .otherwise(0)
    )
    stale = pl.col("valid_on_basis") == "stale_ticker_file"
    plausible = (
        located.join(segments, on="key")
        .with_columns(distance.alias("distance"))
        .filter(
            (pl.col("distance").abs() <= QUERY_SLACK_SESSIONS) | (stale & (pl.col("distance") > 0))
        )
        .with_columns(
            pl.when(pl.col("distance") == 0)
            .then(0)
            .when(stale & (pl.col("distance") > 0))
            .then(1)
            .otherwise(2)
            .alias("rank")
        )
    )
    filed = (
        plausible.select(*query, "security", "first_session", "last_session")
        .join(filings.select("cik", pl.col("accepted_at").dt.date().alias("filed")), on="cik")
        .filter(
            pl.col("filed").is_between(
                pl.col("first_session") - pl.duration(days=FILING_SLACK_DAYS),
                pl.col("last_session") + pl.duration(days=FILING_SLACK_DAYS),
            )
        )
        .select(*query, "security")
        .unique()
    )
    best = (
        plausible.join(filed, on=[*query, "security"])
        .sort("rank", pl.col("distance").abs())
        .unique(query, keep="first")
        .select(*query, "security")
    )
    near = plausible.select(query).unique().with_columns(pl.lit(True).alias("near"))
    return (
        located.select(*query, "valid_on_basis", "key")
        .join(best, on=query, how="left")
        .join(near, on=query, how="left")
        .with_columns(
            pl.when(pl.col("key").is_null())
            .then(pl.lit("no_bars"))
            .when(pl.col("near").is_null())
            .then(pl.lit("not_trading_near_date"))
            .when(pl.col("security").is_null())
            .then(pl.lit("no_filings_while_trading"))
            .otherwise(pl.lit("matched"))
            .alias("status")
        )
        .select(OWNERS_SCHEMA.keys())
        .cast(pl.Schema(OWNERS_SCHEMA))
        .sort(query)
    )


class _Rename(NamedTuple):
    old_symbol: str
    new_symbol: str
    date: date


def _rename(
    renames: dict[tuple[object, ...], pl.DataFrame],
    symbol: str,
    condition: pl.Expr,
    *,
    last: bool,
) -> _Rename | None:
    matches = renames.get((symbol,))
    if matches is None:
        return None
    found = matches.filter(condition)
    if not found.height:
        return None
    return _Rename(*found.select("old_symbol", "new_symbol", "date").row(-1 if last else 0))


def _timeline(
    points: list[tuple[str, date]],
    first: date,
    last: date,
    into: dict[tuple[object, ...], pl.DataFrame],
    out_of: dict[tuple[object, ...], pl.DataFrame],
) -> list[tuple[str, date]]:
    """One security's (symbol, valid_from) pairs in date order."""
    day = pl.col("date")
    # Walk back from the first anchor through renames into its symbol.
    symbol, since = points[0]
    earlier: list[tuple[str, date]] = []
    while (rename := _rename(into, symbol, (day < since) & (day > first), last=True)) is not None:
        earlier.append((symbol, rename.date))
        symbol, since = rename.old_symbol, rename.date
    timeline = [(symbol, first), *reversed(earlier)]
    # Each later anchor with another symbol switches at the rename between, else at its date.
    for symbol, asof in points[1:]:
        current, current_from = timeline[-1]
        if symbol == current:
            continue
        between = (pl.col("old_symbol") == current) & (day > current_from) & (day <= asof)
        rename = _rename(into, symbol, between, last=False)
        switch = rename.date if rename is not None else asof
        if switch > current_from:
            timeline.append((symbol, switch))
    # Walk forward from the last anchor through renames out of its symbol.
    symbol, since = timeline[-1][0], points[-1][1]
    while (
        rename := _rename(out_of, symbol, (day > since) & (day <= last), last=False)
    ) is not None:
        symbol, since = rename.new_symbol, rename.date
        timeline.append((symbol, since))
    return timeline


INTERVALS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "symbol": pl.String(),
    "valid_from": pl.Date(),
    "valid_to": pl.Date(),
}


def symbol_intervals(
    anchors: pl.DataFrame, segments: pl.DataFrame, name_changes: pl.DataFrame
) -> pl.DataFrame:
    """Each security's symbol over time, from its queries and Alpaca's name changes.

    `anchors` holds a security, a symbol and a date the symbol was the security's. Between two
    anchors with different symbols the switch is the rename between them, else the later anchor;
    renames inside the trading segment extend the chain before the first and after the last.
    `valid_to` is exclusive, and null for the last symbol.
    """
    changes = (
        name_changes.filter(pl.col("symbol") != pl.col("new_symbol"))
        .select(
            pl.col("symbol").alias("old_symbol"),
            "new_symbol",
            pl.col("effective_date").alias("date"),
        )
        .sort("date")
    )
    into = changes.partition_by("new_symbol", as_dict=True)
    out_of = changes.partition_by("old_symbol", as_dict=True)
    bounds = {
        row["security"]: (row["first_session"], row["last_session"])
        for row in segments.iter_rows(named=True)
    }
    rows: list[dict[str, object]] = []
    for (security,), group in anchors.sort("asof").group_by("security", maintain_order=True):
        first, last = bounds[security]
        points = list(group.select("symbol", "asof").iter_rows())
        timeline = _timeline(points, first, last, into, out_of)
        for index, (symbol, valid_from) in enumerate(timeline):
            valid_to = timeline[index + 1][1] if index + 1 < len(timeline) else None
            rows.append(
                {
                    "security": security,
                    "symbol": symbol,
                    "valid_from": valid_from,
                    "valid_to": valid_to,
                }
            )
    return pl.DataFrame(rows, schema=INTERVALS_SCHEMA)


def _segments(context: Context) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Every query's series key, one representative query per key, and the trading segments."""
    bars = pl.scan_parquet(context.tables.glob("daily_bars"))
    keys = series_keys(bars)
    representatives = keys.sort("asof", "symbol").unique("key", keep="last", maintain_order=True)
    representative_bars = (
        bars.join(representatives.lazy(), on=["symbol", "asof"])
        .select("key", "session", "volume")
        .collect()
    )
    segments = trading_segments(representative_bars, context.tables.read("sessions"))
    return keys, representatives, segments


def _security_owners(context: Context, _: str) -> pl.DataFrame:
    keys, _representatives, segments = _segments(context)
    queries = context.tables.read("listings").select(
        "cik", "symbol", pl.col("valid_on").alias("asof"), "valid_on_basis"
    )
    return match_queries(
        queries,
        keys,
        segments,
        context.tables.read("sessions"),
        context.tables.read("filings").select("cik", "accepted_at"),
    )


def _securities(context: Context, _: str) -> pl.DataFrame:
    keys, representatives, segments = _segments(context)
    owners = context.tables.read("security_owners")
    anchors = owners.filter(pl.col("status") == "matched").select("security", "symbol", "asof")
    market = (
        keys.filter(pl.col("symbol") == MARKET_SYMBOL)
        .join(segments, on="key")
        .sort("last_session")
        .tail(1)
        .select("security", "symbol", "asof")
    )
    if market.is_empty():
        raise RuntimeError(f"no bars for the market symbol {MARKET_SYMBOL}")
    anchors = pl.concat([anchors, market]).unique()
    actions = context.tables.read("corporate_actions")
    name_changes = actions.filter(pl.col("kind") == "name_change")
    priced = segments.join(anchors.select("security").unique(), on="security")
    intervals = symbol_intervals(anchors, priced, name_changes)
    return (
        intervals.join(
            priced.select("security", "key", "first_session", "last_session"), on="security"
        )
        .join(
            representatives.select(
                "key", pl.col("symbol").alias("query_symbol"), pl.col("asof").alias("query_asof")
            ),
            on="key",
        )
        .with_columns(pl.col("security").is_in(market.get_column("security")).alias("is_market"))
        .select(SECURITIES_SCHEMA.keys())
        .cast(pl.Schema(SECURITIES_SCHEMA))
        .sort("security", "valid_from")
    )


SECURITY_OWNERS = Step(
    name="security_owners",
    version="1",
    compute=_security_owners,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "listings", "sessions", "filings"),
    checks=(
        checks.schema(OWNERS_SCHEMA),
        checks.not_null("cik", "symbol", "asof", "status"),
        checks.unique("cik", "symbol", "asof"),
    ),
)

SECURITIES = Step(
    name="securities",
    version="1",
    compute=_securities,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "security_owners", "corporate_actions", "sessions"),
    checks=(
        checks.schema(SECURITIES_SCHEMA),
        checks.not_null("security", "symbol", "valid_from", "first_session", "last_session"),
        checks.unique("security", "valid_from"),
    ),
)

STEPS = (SECURITY_OWNERS, SECURITIES)
