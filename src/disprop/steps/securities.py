"""Securities behind the ticker map's price queries, and the companies that issued them.

A query, a symbol resolved at its `valid_on` date, returns the whole history of one security, so
identical histories are one security, whichever of its symbols found it (FB and META). A history
can run past the security's delisting: under SHLD, Sears Holdings' series carries zero-volume
placeholder bars for two years and then the trades of an unrelated fund that took the symbol.
Histories are therefore split into trading segments wherever more than ten sessions pass without a
trade, and a query keeps the segment nearest its date during which its company filed with the
SEC. A security's symbol on each date comes from its queries and
Alpaca's name changes, so a corporate action is matched to the security that held its symbol then.
"""

import hashlib
from datetime import date, timedelta
from typing import NamedTuple

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.prices import MARKET_SYMBOL

# A trading segment ends when more sessions than this pass without a trade.
MAX_IDLE_SESSIONS = 10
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


# A history is identified by its first bars, which stay fixed as the history grows daily.
KEY_BARS = 5


def _key(first: date, closes: list[int], volumes: list[int]) -> str:
    text = f"{first}|{closes}|{volumes}"
    return hashlib.sha256(text.encode()).hexdigest()[:12]


def series_keys(bars: pl.LazyFrame) -> pl.DataFrame:
    """Identify each query's history by its first bars, identical for one security.

    The start of a history does not change when later bars arrive or when partitions are fetched
    on different days, unlike its end. For some renames Alpaca returns the old ticker's history
    only up to the rename (WISH, renamed LOGC in 2024), so a key can hold histories of different
    lengths, and its longest is its representative. Closes enter as integers of a ten-thousandth,
    because floating-point values can format differently.
    """
    return (
        bars.sort("session")
        .group_by("symbol", "asof")
        .agg(
            pl.col("session").first().alias("first"),
            (pl.col("close") * 10_000).round().cast(pl.Int64).head(KEY_BARS).alias("closes"),
            pl.col("volume").head(KEY_BARS).alias("volumes"),
            pl.len().alias("bars"),
        )
        .collect()
        .with_columns(
            pl.struct("first", "closes", "volumes")
            .map_elements(
                lambda row: _key(row["first"], list(row["closes"]), list(row["volumes"])),
                return_dtype=pl.String,
            )
            .alias("key")
        )
        .select("symbol", "asof", "key", "bars")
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
    """Assign each (cik, symbol, asof) query to a trading segment during which its company filed.

    SEC lists tickers months before an IPO or spin-off starts trading and, before July 2020 and
    even in that month's regenerated file, long after a delisting, so a query's date can lie far
    outside the right segment. Among segments during which the company filed with the SEC, the one
    containing the date wins, then for a stale capture the nearest one before it, then the nearest.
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
    candidates = (
        located.join(segments, on="key")
        .with_columns(distance.alias("distance"))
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
        candidates.select(*query, "security", "first_session", "last_session")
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
        candidates.join(filed, on=[*query, "security"])
        .sort("rank", pl.col("distance").abs())
        .unique(query, keep="first")
        .select(*query, "security")
    )
    traded = candidates.select(query).unique().with_columns(pl.lit(True).alias("traded"))
    return (
        located.select(*query, "valid_on_basis", "key")
        .join(best, on=query, how="left")
        .join(traded, on=query, how="left")
        .with_columns(
            pl.when(pl.col("key").is_null())
            .then(pl.lit("no_bars"))
            .when(pl.col("traded").is_null())
            .then(pl.lit("no_trades"))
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


# A sighting of a symbol this long after the security renamed away from it still agrees with the
# rename: SEC's ticker file drops old symbols weeks or months late.
SIGHTING_LAG = timedelta(days=180)


def _symbol_at(chain: list[tuple[str, date]], when: date) -> str:
    current = chain[0][0]
    for symbol, since in chain:
        if since > when:
            break
        current = symbol
    return current


def _agreement(chain: list[tuple[str, date]], points: list[tuple[str, date]]) -> int:
    return sum(
        symbol in (_symbol_at(chain, asof), _symbol_at(chain, asof - SIGHTING_LAG))
        for symbol, asof in points
    )


def _timeline(
    points: list[tuple[str, date]],
    first: date,
    last: date,
    renames: list[_Rename],
    first_seen: dict[str, date],
) -> list[tuple[str, date]]:
    """One security's (symbol, valid_from) pairs in date order.

    Alpaca's renames are the backbone: from each possible starting symbol, the renames whose old
    symbol is the current one are followed in date order. The chain that agrees with most of the
    security's sightings wins, and of equals the one that passes through more sighted symbols, so
    a stale sighting of an old symbol long after a rename does not undo the rename. Without any
    rename on record, the sighted symbols follow each other in the order they were first seen, each
    from its first sighting; a symbol that the renames leave out starts at its first sighting if
    that comes after the chain's last rename.
    """
    symbols = {symbol for symbol, _ in points}
    relevant = sorted(
        {
            rename
            for rename in renames
            if (rename.old_symbol in symbols or rename.new_symbol in symbols)
            and first < rename.date <= last
        },
        key=lambda rename: (rename.date, rename.old_symbol, rename.new_symbol),
    )
    best: list[tuple[str, date]] = []
    best_score = (-1, -1)
    for start in sorted(symbols | {rename.old_symbol for rename in relevant}):
        chain = [(start, first)]
        for rename in relevant:
            if rename.old_symbol == chain[-1][0] and rename.date > chain[-1][1]:
                chain.append((rename.new_symbol, rename.date))
        score = (_agreement(chain, points), len(symbols & {symbol for symbol, _ in chain}))
        if score > best_score:
            best, best_score = chain, score
    if len(best) == 1:
        best = []
    unexplained = sorted(
        (first_seen[symbol], symbol)
        for symbol in symbols
        if all(symbol != chained for chained, _ in best)
    )
    for seen, symbol in unexplained:
        if not best:
            best.append((symbol, first))
        elif seen > best[-1][1]:
            best.append((symbol, seen))
    return best


INTERVALS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "symbol": pl.String(),
    "valid_from": pl.Date(),
    "valid_to": pl.Date(),
}


def symbol_intervals(
    anchors: pl.DataFrame, segments: pl.DataFrame, name_changes: pl.DataFrame
) -> pl.DataFrame:
    """Each security's symbol over time, from Alpaca's renames, checked against its sightings.

    `anchors` holds a security, a symbol, a date the symbol was seen as the security's (`asof`)
    and the date it was first seen anywhere (`first_seen`). `valid_to` is exclusive, and null for
    the last symbol.
    """
    changes = name_changes.filter(pl.col("symbol") != pl.col("new_symbol"))
    by_symbol: dict[str, list[_Rename]] = {}
    for old, new, when in changes.select("symbol", "new_symbol", "effective_date").iter_rows():
        rename = _Rename(old, new, when)
        by_symbol.setdefault(old, []).append(rename)
        by_symbol.setdefault(new, []).append(rename)
    bounds = {
        row["security"]: (row["first_session"], row["last_session"])
        for row in segments.iter_rows(named=True)
    }
    rows: list[dict[str, object]] = []
    ordered = anchors.sort("asof", "symbol")
    for (security,), group in ordered.group_by("security", maintain_order=True):
        first, last = bounds[security]
        points = list(group.select("symbol", "asof").iter_rows())
        first_seen = dict(group.group_by("symbol").agg(pl.col("first_seen").min()).iter_rows())
        renames = [rename for symbol, _ in points for rename in by_symbol.get(symbol, [])]
        timeline = _timeline(points, first, last, renames, first_seen)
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
    representatives = keys.sort("bars", "asof", "symbol").unique(
        "key", keep="last", maintain_order=True
    )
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
    seen = context.tables.read("listings").select(
        "cik", "symbol", pl.col("first_seen").dt.date().alias("first_seen")
    )
    anchors = (
        owners.filter(pl.col("status") == "matched")
        .join(seen, on=["cik", "symbol"])
        .select("security", "symbol", "asof", "first_seen")
    )
    market = (
        keys.filter(pl.col("symbol") == MARKET_SYMBOL)
        .join(segments, on="key")
        .sort("last_session")
        .tail(1)
        .select("security", "symbol", "asof", pl.col("asof").alias("first_seen"))
    )
    if market.is_empty():
        raise RuntimeError(f"no bars for the market symbol {MARKET_SYMBOL}")
    anchors = pl.concat([anchors, market]).unique().sort("security", "asof", "symbol")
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
    version="5",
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
    version="6",
    compute=_securities,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "security_owners", "listings", "corporate_actions", "sessions"),
    checks=(
        checks.schema(SECURITIES_SCHEMA),
        checks.not_null("security", "symbol", "valid_from", "first_session", "last_session"),
        checks.unique("security", "valid_from"),
    ),
)

STEPS = (SECURITY_OWNERS, SECURITIES)
