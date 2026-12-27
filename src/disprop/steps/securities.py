"""Securities behind the ticker map's price queries, and the companies that issued them.

`security_bars` holds every trade of each security, one security for each spell of trading, put
together from Alpaca's answers to the queries and the symbols' own bars (`disprop.histories`). A
query keeps the spell nearest its date during which its company filed with the SEC. A company that
is gone was asked for as of two dates, whose securities can differ (`settle_ended`), and the
spells no query found go to the companies then listed with their symbol (`unfound_matches`).

A security's symbol on each date is the one its session traded under: Alpaca's bars of each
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

from datetime import timedelta

import polars as pl

from disprop import checks
from disprop.histories import (
    BAR,
    MAX_IDLE_SESSIONS,
    PRICES,
    completed,
    repeats,
    series_keys,
    spells,
    symbol_runs,
    unfound,
)
from disprop.ownership import LISTED_AS_OF, REFRESHED
from disprop.pipeline import Context, Step, latest, latest_partition
from disprop.sessions import with_ordinals
from disprop.steps.listings import is_notes_title, named_shares, normalize_symbol
from disprop.steps.prices import BEFORE_THE_END_BASIS, MARKET_SYMBOL

# A company must have filed within this many days of its security's trading.
FILING_SLACK_DAYS = 92
# A company listed with a symbol this long before or after a spell of trading can have had it then:
# the sightings of a symbol can be a year apart.
LISTING_SLACK = timedelta(days=400)
# The basis of a match that rests on the symbol's own trades.
OWN_TRADES = "own_trades"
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

HISTORIES_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String(),
    "asof": pl.Date(),
    "key": pl.String(),
    # The first session that counts, later than the answer's where another history begins alike.
    "start": pl.Date(),
    "bars": pl.UInt32(),
}

SECURITY_BARS_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "session": pl.Date(),
    "open": pl.Float64(),
    "high": pl.Float64(),
    "low": pl.Float64(),
    "close": pl.Float64(),
    "volume": pl.Int64(),
}

SECURITIES_SCHEMA: dict[str, pl.DataType] = {
    "security": pl.String(),
    "symbol": pl.String(),
    "valid_from": pl.Date(),
    "valid_to": pl.Date(),
    "first_session": pl.Date(),
    "last_session": pl.Date(),
    "is_market": pl.Boolean(),
    # equity, fund or notes; only equity belongs to a company.
    "kind": pl.String(),
}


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
    found = keys.select("symbol", "asof", "key")
    located = with_ordinals(
        queries.join(found, on=["symbol", "asof"], how="left"), sessions, "asof"
    )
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
    best = (
        candidates.join(_filed_during(candidates, filings), on=["cik", "security"])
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


def unfound_matches(
    matched: pl.DataFrame,
    unfound: pl.DataFrame,
    own: pl.DataFrame,
    listings: pl.DataFrame,
    filings: pl.DataFrame,
) -> pl.DataFrame:
    """Companies for the spells of trading that no query found, in the form of matched queries.

    A query finds one spell, but a delisted company can be listed again (Super Micro in 2020) or
    trade on after a bankruptcy (Valaris in 2021). A spell counts as a company's if it traded
    under a symbol the company was listed with at about that time, and the company filed then.

    `unfound` holds the spells' trades (security, session, session_ordinal, close, volume), `own`
    those made under each symbol itself, `listings` when each company was seen with a symbol
    (cik, symbol, first_seen, last_seen, from_archive), and `filings` each company's filings.
    """
    # SEC's ticker file held a list of 2015 until October 2019.
    old_list = pl.col("from_archive") & (pl.col("first_seen").dt.date() < REFRESHED)
    seen = listings.select(
        "cik",
        "symbol",
        pl.when(old_list)
        .then(pl.lit(LISTED_AS_OF))
        .otherwise(pl.col("first_seen").dt.date())
        .alias("since"),
        pl.col("last_seen").dt.date().alias("until"),
    )
    under = (
        symbol_runs(unfound, own, "security")
        .join(seen, on="symbol")
        .filter(
            pl.col("last_session") >= pl.col("since") - LISTING_SLACK,
            pl.col("first_session") <= pl.col("until") + LISTING_SLACK,
        )
        .sort("shared", descending=True)
        .unique(["cik", "symbol", "first_session"], keep="first")
    )
    return (
        under.join(_filed_during(under, filings), on=["cik", "security"], how="semi")
        .select(
            "cik",
            "symbol",
            pl.col("first_session").alias("asof"),
            pl.lit(OWN_TRADES).alias("valid_on_basis"),
            "security",
            pl.lit("matched").alias("status"),
        )
        .join(matched, on=["cik", "symbol", "asof"], how="anti")
        .cast(pl.Schema(OWNERS_SCHEMA))
    )


def _filed_during(spans: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """The pairs of company and security (cik, security) of which the company filed between the
    `first_session` and the `last_session`."""
    slack = pl.duration(days=FILING_SLACK_DAYS)
    return (
        spans.select("cik", "security", "first_session", "last_session")
        .join(filings.select("cik", pl.col("accepted_at").dt.date().alias("filed")), on="cik")
        .filter(
            pl.col("filed").is_between(
                pl.col("first_session") - slack, pl.col("last_session") + slack
            )
        )
        .select("cik", "security")
        .unique()
    )


def settle_ended(
    matched: pl.DataFrame, trades: pl.DataFrame, symbol_bars: pl.DataFrame, filings: pl.DataFrame
) -> pl.DataFrame:
    """The matched queries without those that found another's security for a company that is gone.

    On the date before its end the symbol was surely the company's, but Alpaca can know no
    security for it then, where the symbol came with the bankruptcy (SIVBQ). The later date can
    find that security, or whoever took the symbol since (BUFF, now an Innovator fund). So beside
    the earlier date's security the later's counts only if it traded under the symbol while the
    company filed, such as the shares a bankrupt company listed anew (KEG).

    `matched` is as `match_queries` gives it, `trades` each security's traded bars (security,
    session, close, volume), `symbol_bars` those traded under each symbol itself, and `filings`
    each company's filings (cik, accepted_at).
    """
    company_symbol = ["cik", "symbol"]
    query = [*company_symbol, "asof"]
    found = pl.col("status") == "matched"
    early = matched.filter(pl.col("valid_on_basis") == BEFORE_THE_END_BASIS)
    late = matched.join(early, on=company_symbol, how="semi").filter(
        pl.col("valid_on_basis") != BEFORE_THE_END_BASIS
    )
    pairs = early.join(late, on=company_symbol, suffix="_late")
    both = pairs.filter(
        found, pl.col("status_late") == "matched", pl.col("security") != pl.col("security_late")
    )
    filed = filings.group_by("cik").agg(
        pl.col("accepted_at").min().dt.date().alias("first_filed"),
        pl.col("accepted_at").max().dt.date().alias("last_filed"),
    )
    its_own = (
        both.select(*company_symbol, pl.col("security_late").alias("security"))
        .join(trades, on="security")
        .join(symbol_bars.select("symbol", *BAR), on=["symbol", *BAR])
        .join(filed, on="cik")
        .filter(pl.col("session").is_between(pl.col("first_filed"), pl.col("last_filed")))
        .group_by(company_symbol)
        .agg(pl.len().alias("its_own"))
        .filter(pl.col("its_own") >= MIN_UNQUERIED_SESSIONS)
    )
    another = both.join(its_own, on=company_symbol, how="anti")
    repeated = pairs.filter(found, pl.col("security") == pl.col("security_late"))
    only_early = pairs.filter(found, pl.col("status_late") != "matched")
    dropped = pl.concat(
        [
            pairs.filter(~found).select(query),
            *(
                one.select(*company_symbol, pl.col("asof_late").alias("asof"))
                for one in (another, repeated, only_early)
            ),
        ]
    )
    return matched.join(dropped, on=query, how="anti")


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
    matched = traded.select("security", "query_symbol", *BAR).join(
        symbol_bars.select("symbol", *BAR), on=BAR, how="left"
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


def _query_histories(context: Context, _: str) -> pl.DataFrame:
    keys = series_keys(pl.scan_parquet(context.tables.glob("daily_bars")))
    return keys.select(HISTORIES_SCHEMA.keys()).cast(pl.Schema(HISTORIES_SCHEMA))


def _representatives(histories: pl.DataFrame) -> pl.DataFrame:
    """The query with the longest answer for each history (`key`)."""
    return histories.sort("bars", "asof", "symbol").unique("key", keep="last", maintain_order=True)


def _security_bars(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    trades = (
        pl.scan_parquet(tables.glob("daily_bars"))
        .join(_representatives(tables.read("query_histories")).lazy(), on=["symbol", "asof"])
        .filter(pl.col("session") >= pl.col("start"), pl.col("volume") > 0)
        .select("key", "session", *PRICES)
        .collect()
    )
    # Up to the answers' last session, since the two are fetched one after the other.
    own = tables.read("symbol_bars", columns=("symbol", "session", *PRICES)).filter(
        pl.col("session") <= trades.get_column("session").max()
    )
    whole, loose = completed(trades, own, tables.read("sessions"))
    more = unfound(loose, tables.read("listings").get_column("symbol"))
    return (
        spells(pl.concat([whole, more.select(whole.columns)]))
        .cast(pl.Schema(SECURITY_BARS_SCHEMA))
        .sort("security", "session")
    )


def _spells(bars: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    """Each security's first and last session, with their ordinals, and the history it is of."""
    spans = bars.group_by("security").agg(
        pl.col("session").min().alias("first_session"),
        pl.col("session").max().alias("last_session"),
    )
    return (
        with_ordinals(with_ordinals(spans, sessions, "first_session"), sessions, "last_session")
        .rename({"first_session_ordinal": "first_ordinal", "last_session_ordinal": "last_ordinal"})
        .with_columns(pl.col("security").str.split(".").list.first().alias("key"))
        .sort("security")
    )


def _security_owners(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    sessions = tables.read("sessions")
    bars = tables.read("security_bars", columns=("security", *BAR))
    own = tables.read("symbol_bars", columns=("symbol", *BAR))
    filings = tables.read("filings").select("cik", "accepted_at")
    segments = _spells(bars, sessions)
    matched = match_queries(
        tables.read("bar_queries"), tables.read("query_histories"), segments, sessions, filings
    )
    repeated = repeats(bars)
    matched = (
        matched.join(repeated, on="security", how="left")
        .with_columns(pl.coalesce("carried_by", "security").alias("security"))
        .drop("carried_by")
    )
    matched = settle_ended(matched, bars, own, filings)
    unfound = bars.join(matched, on="security", how="anti").join(
        repeated, on="security", how="anti"
    )
    more = unfound_matches(
        matched,
        with_ordinals(unfound, sessions, "session"),
        own,
        tables.read("listings"),
        filings,
    )
    return pl.concat([matched, more]).sort("cik", "symbol", "asof")


def _securities(context: Context, _: str) -> pl.DataFrame:
    histories = context.tables.read("query_histories")
    bars = context.tables.read("security_bars", columns=("security", *BAR))
    segments = _spells(bars, context.tables.read("sessions"))
    owners = context.tables.read("security_owners").filter(pl.col("status") == "matched")
    market = (
        histories.filter(pl.col("symbol") == MARKET_SYMBOL)
        .join(segments, on="key")
        .sort("last_session")
        .tail(1)
        .select("security")
    )
    if market.is_empty():
        raise RuntimeError(f"no bars for the market symbol {MARKET_SYMBOL}")
    priced = segments.join(pl.concat([owners.select("security"), market]).unique(), on="security")
    asked = _representatives(histories).select("key", pl.col("symbol").alias("query_symbol"))
    queries = histories.join(priced, on="key").select("security", "symbol")
    intervals = symbol_intervals(
        bars.join(priced.join(asked, on="key", how="left"), on="security"),
        context.tables.read("symbol_bars", columns=("symbol", *BAR)),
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
        intervals.join(priced.select("security", "first_session", "last_session"), on="security")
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


QUERY_HISTORIES = Step(
    name="query_histories",
    version="1",
    compute=_query_histories,
    partitions=lambda _: ["all"],
    inputs=("daily_bars",),
    checks=(
        checks.schema(HISTORIES_SCHEMA),
        checks.not_null(*HISTORIES_SCHEMA),
        checks.unique("symbol", "asof"),
    ),
)

SECURITY_BARS = Step(
    name="security_bars",
    version="3",
    compute=_security_bars,
    partitions=lambda _: ["all"],
    inputs=("daily_bars", "query_histories", "symbol_bars", "listings", "sessions"),
    checks=(
        checks.schema(SECURITY_BARS_SCHEMA),
        checks.not_null("security", "session", "close", "volume"),
        checks.unique("security", "session"),
    ),
)

SECURITY_OWNERS = Step(
    name="security_owners",
    version="11",
    compute=_security_owners,
    partitions=lambda _: ["all"],
    inputs=(
        "query_histories",
        "security_bars",
        "bar_queries",
        "symbol_bars",
        "listings",
        "sessions",
        "filings",
    ),
    checks=(
        checks.schema(OWNERS_SCHEMA),
        checks.not_null("cik", "symbol", "asof", "status"),
        checks.unique("cik", "symbol", "asof"),
    ),
)

SECURITIES = Step(
    name="securities",
    version="14",
    compute=_securities,
    partitions=lambda _: ["all"],
    inputs=(
        "query_histories",
        "security_bars",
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

STEPS = (QUERY_HISTORIES, SECURITY_BARS, SECURITY_OWNERS, SECURITIES)
