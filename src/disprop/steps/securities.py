"""Securities behind the ticker map's price queries, and the companies that issued them.

A query, a symbol resolved at its `valid_on` date, returns the whole history of one security, so
identical histories are one security, whichever of its symbols found it (FB and META). A history
can run past the security's delisting: under SHLD, Sears Holdings' series carries zero-volume
placeholder bars for two years and then the trades of an unrelated fund that took the symbol.
Histories are therefore split into trading segments wherever more than ten sessions pass without a
trade, and a query keeps the segment nearest its date during which its company filed with the
SEC. A security's symbol on each date is the one its session traded under: Alpaca's bars of each
symbol by itself, without its symbol mapping, date every ticker change to the session, so a
corporate action is matched to the security that held its symbol then. Neither SEC's sightings nor
Alpaca's rename records can: the records start in 2019, and SEC's ticker file kept former tickers
for years (Aviragen's BOTA, which it left in April 2016, until 2019).

Some companies' symbols find securities that are not their shares, and those belong to no company:
exchange-traded notes or other debt, which a company's cover pages title only as such (Bank of
Montreal's MicroSectors notes FNGU, renamed FNGA), and funds. A security still trading is also
recognized by its name in Alpaca's asset list ("Innovator U.S. Equity Ultra Buffer ETF", "Qwest
Corporation 6.500% Senior Notes due 2051") and by SEC's ticker file of funds (Vanguard's MGC under
a shell's old cover-page symbol). Both lists are current, so a security that stopped trading is a
fund if an archived capture of the fund file, taken while it traded, lists its symbol of the time
(the HART ETF under a non-traded REIT's symbol). When a company also lists a fund symbol, in the
current company file or in a capture of it within three months, the company is trusted, because
the fund file keeps the symbols of funds that closed or never launched (IA, which Innovative
Solutions & Support took in 2026).
"""

import hashlib
from datetime import date

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step, latest, latest_partition
from disprop.steps.listings import is_notes_title, named_shares, normalize_symbol
from disprop.steps.prices import MARKET_SYMBOL

# A trading segment ends when more sessions than this pass without a trade.
MAX_IDLE_SESSIONS = 10
# A company must have filed within this many days of its security's trading segment.
FILING_SLACK_DAYS = 92
# How near a capture of SEC's company ticker file must be to a capture of its fund ticker file for
# the company to vouch for the symbol.
COMPANY_FILE_WINDOW_DAYS = 92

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
    # equity, fund or notes; only equity belongs to a company.
    "kind": pl.String(),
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


# Sessions a symbol must explain to count for a security that no query of it found.
MIN_UNQUERIED_SESSIONS = 3

INTERVALS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "symbol": pl.String(),
    "valid_from": pl.Date(),
    "valid_to": pl.Date(),
}


def symbol_intervals(
    traded: pl.DataFrame, symbol_bars: pl.DataFrame, known: pl.DataFrame
) -> pl.DataFrame:
    """Each security's symbol over time: the symbol under which each of its sessions traded.

    `traded` holds each security's traded bars (security, session, close, volume, query_symbol),
    `symbol_bars` the bars traded under each symbol itself (symbol, session, close, volume), and
    `known` the (security, symbol) pairs of the queries that found each security. A security's
    session traded under the symbol whose own bar equals it; where several do, the one equal to
    more of the security's sessions wins. A symbol the security was not found by must explain at
    least MIN_UNQUERIED_SESSIONS of them, because shells trading 100 shares at $10 coincide. A
    session that no symbol's bars explain keeps the symbol before it, or else the one after it,
    and a security that none explain keeps the symbol it was queried by. `valid_to` is exclusive,
    and null for the last symbol.
    """
    bar = ["session", "close", "volume"]
    matched = traded.select("security", "query_symbol", *bar).join(
        symbol_bars.select("symbol", *bar), on=bar, how="left"
    )
    support = (
        matched.drop_nulls("symbol")
        .group_by("security", "symbol")
        .len("support")
        .join(
            known.with_columns(pl.lit(True).alias("known")), on=["security", "symbol"], how="left"
        )
        .filter(pl.col("known").is_not_null() | (pl.col("support") >= MIN_UNQUERIED_SESSIONS))
        .drop("known")
    )
    matched = matched.with_columns(
        pl.when(
            pl.struct("security", "symbol").is_in(
                support.select(pl.struct("security", "symbol")).to_series().implode()
            )
        )
        .then(pl.col("symbol"))
        .alias("symbol")
    )
    labeled = (
        matched.join(support, on=["security", "symbol"], how="left")
        .sort(
            "security",
            "session",
            "support",
            "symbol",
            descending=[False, False, True, False],
            nulls_last=True,
        )
        .unique(["security", "session"], keep="first")
        .sort("security", "session")
        .with_columns(
            pl.coalesce(
                pl.col("symbol").forward_fill().backward_fill().over("security"),
                "query_symbol",
            ).alias("symbol")
        )
    )
    switched = pl.col("symbol") != pl.col("symbol").shift(1).over("security")
    return (
        labeled.with_columns(switched.fill_null(True).cum_sum().over("security").alias("run"))
        .group_by("security", "run")
        .agg(pl.col("symbol").first(), pl.col("session").min().alias("valid_from"))
        .sort("security", "valid_from")
        .with_columns(pl.col("valid_from").shift(-1).over("security").alias("valid_to"))
        .select(INTERVALS_SCHEMA.keys())
        .cast(pl.Schema(INTERVALS_SCHEMA))
    )


def notes_symbols(cover_pages: pl.DataFrame) -> pl.DataFrame:
    """The (cik, symbol) pairs that a company's cover pages title, every time, as notes or debt.

    A company may list its notes under its share symbol (Microsoft's notes as MSFT), so a symbol
    that any of its titles calls shares stays equity.
    """
    return (
        cover_pages.filter(pl.col("security_title").is_not_null())
        .select(
            "cik",
            pl.col("trading_symbol").map_elements(normalize_symbol, pl.String).alias("symbol"),
            pl.col("security_title").map_elements(is_notes_title, pl.Boolean).alias("notes"),
        )
        .group_by("cik", "symbol")
        .agg(pl.col("notes").all())
        .filter("notes")
        .select("cik", "symbol")
    )


# Names of funds and of listed notes in Alpaca's asset list, as "Vanguard Morningstar Mega Cap
# ETF" and "Qwest Corporation 6.500% Senior Notes due 2051", and names that call a security shares.
FUND_NAME = r"(?i)\bETFs?\b|\bfunds?\b"
NOTES_NAME = r"(?i)\bETNs?\b|\bnotes?\b|\bdebentures?\b"
ETN_NAME = r"(?i)\bETNs?\b"
EQUITY_NAME = r"(?i)common stock|common shares|ordinary shares|depositary"


def archived_funds(
    intervals: pl.DataFrame,
    segments: pl.DataFrame,
    fund_captures: pl.DataFrame,
    company_captures: pl.DataFrame,
) -> pl.DataFrame:
    """The securities that traded under a symbol which a capture of SEC's fund file listed then
    and no capture of its company file within COMPANY_FILE_WINDOW_DAYS lists.

    `intervals` holds each security's symbols over time, `segments` its first and last sessions,
    and both kinds of capture (captured, symbol).
    """
    sighted = (
        intervals.join(segments.select("security", "first_session", "last_session"), on="security")
        .join(fund_captures, on="symbol")
        .filter(
            pl.col("captured") >= pl.col("valid_from"),
            pl.col("valid_to").is_null() | (pl.col("captured") < pl.col("valid_to")),
            pl.col("captured").is_between(pl.col("first_session"), pl.col("last_session")),
        )
        .select("security", "symbol", "captured")
        .unique()
    )
    vouched = (
        sighted.join(company_captures.rename({"captured": "listed"}), on="symbol")
        .filter(
            (pl.col("listed") - pl.col("captured")).dt.total_days().abs()
            <= COMPANY_FILE_WINDOW_DAYS
        )
        .select("security", "symbol", "captured")
        .unique()
    )
    return (
        sighted.join(vouched, on=["security", "symbol", "captured"], how="anti")
        .select("security")
        .unique()
    )


def security_kinds(
    owners: pl.DataFrame,
    intervals: pl.DataFrame,
    segments: pl.DataFrame,
    notes: pl.DataFrame,
    fund_symbols: set[str],
    names: pl.DataFrame,
    fund_captures: pl.DataFrame,
    company_captures: pl.DataFrame,
    shares: pl.DataFrame,
) -> pl.DataFrame:
    """Each security's kind: notes, fund or equity.

    `owners` holds matched queries (cik, symbol, security); `intervals` each security's symbols
    over time, `valid_to` null for the current one; `segments` each security's first and last
    sessions and `last_ordinal`; `notes` the (cik, symbol) pairs titled only as notes;
    `fund_symbols` the fund file's symbols that no company lists; `names` the (symbol, name) of
    every security trading now; `fund_captures` and `company_captures` the (captured, symbol) of
    every archived capture of SEC's fund and company ticker files; `shares` the (cik, symbol)
    pairs that a cover page names as shares.

    A security is notes if a company that found it titles one of its symbols only as notes, so a
    renamed note goes with it. A security still trading is notes or a fund if its name says so, and
    a fund if it trades under a fund symbol and its name does not call it shares. A security that
    stopped trading is a fund if an archived capture of the fund file lists its symbol of the time.
    The issuer of an exchange-traded note still trading has issued others, whose names no list
    keeps once they are called (UBS's MLPI, Credit Suisse's XIV), so its securities that no cover
    page names as shares are notes too.
    """
    owned = owners.select("cik", "security").unique().join(intervals, on="security")
    noted = pl.concat(
        [owners.select("cik", "symbol", "security"), owned.select("cik", "symbol", "security")]
    ).join(notes, on=["cik", "symbol"])
    latest = segments.get_column("last_ordinal").max()
    trading = segments.filter(pl.col("last_ordinal") >= pl.lit(latest) - MAX_IDLE_SESSIONS)
    current = (
        intervals.filter(pl.col("valid_to").is_null())
        .join(trading.select("security"), on="security")
        .join(names.select("symbol", "name"), on="symbol", how="left")
        .with_columns(pl.col("name").fill_null(""))
    )
    named_notes = current.filter(pl.col("name").str.contains(NOTES_NAME))
    issuers = (
        owned.join(current.filter(pl.col("name").str.contains(ETN_NAME)), on="security", how="semi")
        .get_column("cik")
        .unique()
    )
    issued = owned.filter(pl.col("cik").is_in(issuers.implode()))
    unnamed = issued.join(
        issued.join(shares, on=["cik", "symbol"], how="semi"), on=["cik", "security"], how="anti"
    )
    stopped = segments.filter(pl.col("last_ordinal") < pl.lit(latest) - MAX_IDLE_SESSIONS)
    funds = pl.concat(
        [
            current.filter(
                pl.col("name").str.contains(FUND_NAME)
                | (
                    pl.col("symbol").is_in(sorted(fund_symbols))
                    & ~pl.col("name").str.contains(EQUITY_NAME)
                )
            ).select("security"),
            archived_funds(intervals, stopped, fund_captures, company_captures),
        ]
    )
    security = pl.col("security")
    return (
        intervals.select("security")
        .unique()
        .with_columns(
            pl.when(
                security.is_in(noted.get_column("security").implode())
                | security.is_in(named_notes.get_column("security").implode())
                | security.is_in(unnamed.get_column("security").implode())
            )
            .then(pl.lit("notes"))
            .when(security.is_in(funds.get_column("security").implode()))
            .then(pl.lit("fund"))
            .otherwise(pl.lit("equity"))
            .alias("kind")
        )
        .sort("security")
    )


def _segments(context: Context) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Every query's series key, one representative query per key, its bars, and the trading
    segments."""
    bars = pl.scan_parquet(context.tables.glob("daily_bars"))
    keys = series_keys(bars)
    representatives = keys.sort("bars", "asof", "symbol").unique(
        "key", keep="last", maintain_order=True
    )
    representative_bars = (
        bars.join(representatives.lazy(), on=["symbol", "asof"])
        .select("key", "session", "close", "volume")
        .collect()
    )
    segments = trading_segments(representative_bars, context.tables.read("sessions"))
    return keys, representatives, representative_bars, segments


def _security_owners(context: Context, _: str) -> pl.DataFrame:
    keys, _representatives, _bars, segments = _segments(context)
    return match_queries(
        context.tables.read("bar_queries"),
        keys,
        segments,
        context.tables.read("sessions"),
        context.tables.read("filings").select("cik", "accepted_at"),
    )


def _securities(context: Context, _: str) -> pl.DataFrame:
    keys, representatives, representative_bars, segments = _segments(context)
    owners = context.tables.read("security_owners").filter(pl.col("status") == "matched")
    market = (
        keys.filter(pl.col("symbol") == MARKET_SYMBOL)
        .join(segments, on="key")
        .sort("last_session")
        .tail(1)
        .select("security")
    )
    if market.is_empty():
        raise RuntimeError(f"no bars for the market symbol {MARKET_SYMBOL}")
    priced = segments.join(pl.concat([owners.select("security"), market]).unique(), on="security")
    queried = priced.join(
        representatives.select("key", pl.col("symbol").alias("query_symbol")), on="key"
    )
    traded = representative_bars.join(queried, on="key").filter(
        pl.col("session").is_between(pl.col("first_session"), pl.col("last_session")),
        pl.col("volume") > 0,
    )
    queries = keys.join(priced.select("key", "security"), on="key").select("security", "symbol")
    intervals = symbol_intervals(
        traded,
        context.tables.read("symbol_bars", columns=("symbol", "session", "close", "volume")),
        pl.concat([queries, owners.select("security", "symbol")]).unique(),
    )
    company_symbols = {
        normalize_symbol(symbol)
        for symbol in context.tables.read("companies").get_column("tickers").explode().drop_nulls()
    }
    fund_tickers = context.tables.read("fund_tickers", [latest_partition(context, "fund_tickers")])
    assets = context.tables.read("alpaca_assets", [latest_partition(context, "alpaca_assets")])
    company_captures = (
        context.tables.read("archived_tickers")
        .select(
            pl.col("captured_at").dt.date().alias("captured"),
            pl.col("ticker").map_elements(normalize_symbol, pl.String).alias("symbol"),
        )
        .unique()
    )
    fund_captures = (
        context.tables.read("archived_fund_tickers")
        .select(pl.col("captured_at").dt.date().alias("captured"), "symbol")
        .unique()
    )
    kinds = security_kinds(
        owners,
        intervals,
        priced,
        notes_symbols(context.tables.read("cover_pages")),
        set(fund_tickers.get_column("symbol").to_list()) - company_symbols,
        assets.filter(pl.col("status") == "active").select("symbol", "name"),
        fund_captures,
        company_captures,
        named_shares(context.tables.read("cover_pages")),
    )
    is_market = pl.col("security").is_in(market.get_column("security").implode())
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
        .join(kinds, on="security")
        .with_columns(
            is_market.alias("is_market"),
            # The market proxy is an ETF that no company owns.
            pl.when(is_market).then(pl.lit("fund")).otherwise(pl.col("kind")).alias("kind"),
        )
        .select(SECURITIES_SCHEMA.keys())
        .cast(pl.Schema(SECURITIES_SCHEMA))
        .sort("security", "valid_from")
    )


SECURITY_OWNERS = Step(
    name="security_owners",
    version="6",
    compute=_security_owners,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "bar_queries", "sessions", "filings"),
    checks=(
        checks.schema(OWNERS_SCHEMA),
        checks.not_null("cik", "symbol", "asof", "status"),
        checks.unique("cik", "symbol", "asof"),
    ),
)

SECURITIES = Step(
    name="securities",
    version="10",
    compute=_securities,
    partitions=lambda _: ["all"],
    inputs=(
        "daily_bars",
        "symbol_bars",
        "security_owners",
        "sessions",
        "cover_pages",
        "companies",
        "fund_tickers",
        "alpaca_assets",
        "archived_tickers",
        "archived_fund_tickers",
    ),
    reads=latest("fund_tickers", "alpaca_assets"),
    checks=(
        checks.schema(SECURITIES_SCHEMA),
        checks.not_null(
            "security", "symbol", "valid_from", "first_session", "last_session", "kind"
        ),
        checks.unique("security", "valid_from"),
    ),
)

STEPS = (SECURITY_OWNERS, SECURITIES)
