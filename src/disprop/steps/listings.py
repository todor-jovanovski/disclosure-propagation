"""The ticker history of each company's listed common equity (spec 3.2).

Observations come from annual-report cover pages, dated by acceptance; from the Internet Archive's
roughly monthly captures of SEC's ticker file since August 2017, dated by capture; from SEC's
current company data, dated by the submissions snapshot; and, for a delisted company that none of
them names, from the text of its last annual report (`stated_tickers`). Alpaca resolves a ticker to
its company as of a date, so one ticker with a date at which it was observed is enough to fetch a
company's whole price history across renames. Debt, preferred shares, warrants, units and rights are
excluded by their cover-page title when one exists and by their symbol otherwise.

Registrants that file one report together (a utility and its subsidiaries, a REIT and its
operating partnership) share one cover page, which often does not say whose each security is, so
every one of them sights it; a registrant does not list a symbol that SEC's ticker file never maps
to it but maps to a co-registrant, as a subsidiary does not list its parent's common stock.

SEC did not maintain its ticker file before July 2020: it stayed frozen for months and was
regenerated in October 2019 and July 2020. A capture from before then shows that the file still
listed a ticker, not that the ticker was valid on that date. Even the maintained file lags renames
and delistings by weeks (it listed FB for Meta on 3 July 2022, after the switch to META on 9 June),
so a symbol's last sighting can fall after it stopped being valid, while its first cannot.
`valid_on`, the date at which a symbol is reliably the company's, is therefore its first sighting
in the maintained file or the current list, else its latest cover page, else the annual report that
states it, else its first sighting in the stale file. The price queries correct it where the
company was gone or not trading yet by then (`bar_queries`).

A last sighting only bounds a symbol's end from below, and nothing shows the end until an
observation lacks the symbol, so a symbol that SEC's current list no longer has `ended_at` the
first observation after its last sighting: a capture of the maintained file, which lists every
company, a later cover page of the company, or the snapshot. That is when the end became known,
which a symbol's later readers need, as when an acronym holds only while its company is listed.
The stale file shows no end, since a capture may predate the symbol.

SEC's separate ticker file of registered funds, a daily snapshot, and the archive's captures of it
since July 2021 name the ETFs whose prices some companies would otherwise carry (see the
securities step).
"""

import re
from datetime import UTC, date, datetime, time, timedelta

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step, today
from disprop.sources import edgar, wayback

LISTINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "symbol": pl.String(),
    "first_seen": pl.Datetime("us", "UTC"),
    "last_seen": pl.Datetime("us", "UTC"),
    "observations": pl.UInt32(),
    "exchange": pl.String(),
    "security_title": pl.String(),
    "from_cover_pages": pl.Boolean(),
    "from_archive": pl.Boolean(),
    "from_current": pl.Boolean(),
    "from_reports": pl.Boolean(),
    "valid_on": pl.Date(),
    "valid_on_basis": pl.String(),
    # The first observation after the last sighting, which shows the symbol gone; null while
    # SEC's current list has it.
    "ended_at": pl.Datetime("us", "UTC"),
}

# Every ticker in each archived capture of SEC's ticker file; `title` is the company's name.
ARCHIVED_TICKERS_SCHEMA: dict[str, pl.DataType] = {
    "captured_at": pl.Datetime("us", "UTC"),
    "cik": pl.Int64(),
    "ticker": pl.String(),
    "title": pl.String(),
}
FIRST_ARCHIVE_YEAR = 2017

# The fund ticker file on the day it was fetched (`snapshot`); `cik` is the fund's registrant.
FUND_TICKERS_SCHEMA: dict[str, pl.DataType] = {
    "snapshot": pl.Date(),
    "cik": pl.Int64(),
    "series_id": pl.String(),
    "class_id": pl.String(),
    "symbol": pl.String(),
}
# Every symbol in each archived capture of SEC's fund ticker file; `cik` is the fund's registrant.
ARCHIVED_FUND_TICKERS_SCHEMA: dict[str, pl.DataType] = {
    "captured_at": pl.Datetime("us", "UTC"),
    "cik": pl.Int64(),
    "symbol": pl.String(),
}
# The archive's first capture of the fund ticker file is of July 2021.
FIRST_FUND_ARCHIVE_YEAR = 2021
# Reports that several registrants can file as one.
JOINT_REPORT_FORMS = (
    "10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "20-F", "20-F/A", "40-F", "40-F/A",
)  # fmt: skip
# The reports of a company that is still there, unlike notices such as Forms 15 and 25.
REPORT_FORMS = ("10-K", "10-KT", "20-F", "40-F", "10-Q", "8-K", "6-K")
# A listed company reports at least every half-year; one silent for longer has stopped.
STOPPED_REPORTING = timedelta(days=200)
# The first capture of SEC's ticker file after it began to be maintained (docs/thesis/notes.md).
MAINTAINED_FROM = datetime(2020, 7, 1, tzinfo=UTC)

_NOT_COMMON_TITLE = re.compile(
    r"\bnotes?\b|debenture|\bbonds?\b|preferred|preference|warrant|\brights?\b|\bunits?\b"
    r"|subordinated|senior|\bdue\s+(19|20)\d\d|%|\bETNs?\b|exchange[- ]traded",
    re.IGNORECASE,
)
# Common units of master limited partnerships are their listed equity.
_COMMON_UNITS = re.compile(r"common units", re.IGNORECASE)
# A class suffix is a single letter after the separator, as in BRK.B; longer suffixes and the
# letters used for preferred shares, warrants, units and rights mark other securities.
_CLASS_SUFFIX = re.compile(r"^[A-Z]{1,5}\.[A-OQSTV-Z]$")
_PLAIN = re.compile(r"^[A-Z]{1,5}$")
# Nasdaq appends letters to a company's symbol for its other securities: W, U and R for warrants,
# units and rights, P, O, N and M for preferred series and Z for others (GIWWW, NFEGP).
_DERIVATIVE_SUFFIX = re.compile(r"^[A-Z]?[WURPONMZ]$")
_AMERICAN_DEPOSITARY = r"(?i)american depositary|\bADSs?\b|\bADRs?\b"
# Exchange-traded notes, whatever else the title says ("Crude Oil Shares Covered Call ETNs").
_ETN_TITLE = re.compile(r"\bETNs?\b|exchange[- ]traded notes?", re.IGNORECASE)
_DEBT_TITLE = re.compile(r"\bnotes?\b|debentures?|\bbonds?\b", re.IGNORECASE)
_EQUITY_TITLE = re.compile(
    r"\bcommon\b|\bordinary\b|\bshares?\b|\bstock\b|depositary|\bADSs?\b|\bADRs?\b|\bunits?\b"
    r"|beneficial interest",
    re.IGNORECASE,
)


def normalize_symbol(symbol: str) -> str:
    """Upper case, with share classes separated by a dot as Alpaca writes them (BRK.B)."""
    return re.sub(r"[-/ ]", ".", symbol.strip().upper())


def is_common_equity(symbol: str, title: str | None, sibling_symbols: set[str]) -> bool:
    if title and _NOT_COMMON_TITLE.search(title) and not _COMMON_UNITS.search(title):
        return False
    if is_derivative_symbol(symbol, sibling_symbols):
        return False
    return bool(_PLAIN.fullmatch(symbol) or _CLASS_SUFFIX.fullmatch(symbol))


def cover_symbols(cover_pages: pl.DataFrame) -> pl.DataFrame:
    """Each symbol on each cover page: (cik, symbol, security_title, date). One tag can hold several
    ("SHP, SHPG", "BIP; BIP UN")."""
    return (
        cover_pages.select(
            "cik",
            pl.col("trading_symbol").str.replace_all(r"[,;&]", "|").str.split("|").alias("symbol"),
            "security_title",
            pl.col("accepted_at").dt.date().alias("date"),
        )
        .explode("symbol")
        .filter(pl.col("symbol").str.strip_chars() != "")
        .with_columns(pl.col("symbol").map_elements(normalize_symbol, pl.String))
        .unique()
    )


def named_shares(cover_pages: pl.DataFrame) -> pl.DataFrame:
    """The symbols that some cover page of a company names as its shares: (cik, symbol).

    American depositary shares count whatever they represent, since a Brazilian company's are
    mostly of its preferred shares, the more liquid class (Cemig's CIG).
    """
    named = cover_symbols(cover_pages)
    siblings = named.group_by("cik").agg(pl.col("symbol").unique().alias("siblings"))
    return (
        named.join(siblings, on="cik")
        .filter(
            pl.struct("symbol", "security_title", "siblings").map_elements(
                lambda row: is_common_equity(
                    row["symbol"], row["security_title"], set(row["siblings"])
                ),
                return_dtype=pl.Boolean,
            )
            | pl.col("security_title").str.contains(_AMERICAN_DEPOSITARY)
        )
        .select("cik", "symbol")
        .unique()
    )


def is_notes_title(title: str) -> bool:
    """A cover-page title of exchange-traded notes, or of other debt that names no shares."""
    return bool(
        _ETN_TITLE.search(title) or (_DEBT_TITLE.search(title) and not _EQUITY_TITLE.search(title))
    )


def is_derivative_symbol(symbol: str, sibling_symbols: set[str]) -> bool:
    """A five-letter symbol extending another symbol of the company by a derivative suffix."""
    return len(symbol) == 5 and any(
        symbol.startswith(base) and _DERIVATIVE_SUFFIX.fullmatch(symbol[len(base) :])
        for base in sibling_symbols
        if 2 <= len(base) <= 4 and _PLAIN.fullmatch(base)
    )


def co_registrants(filings: pl.DataFrame) -> pl.DataFrame:
    """The (cik, other) pairs of companies that filed an annual or quarterly report together."""
    reports = filings.filter(pl.col("form").is_in(JOINT_REPORT_FORMS)).select("accession", "cik")
    return (
        reports.join(reports.rename({"cik": "other"}), on="accession")
        .filter(pl.col("cik") != pl.col("other"))
        .select("cik", "other")
        .unique()
    )


def without_co_registrants(observed: pl.DataFrame, pairs: pl.DataFrame) -> pl.DataFrame:
    """Observations without a registrant's cover-page sightings of a symbol that SEC's ticker file
    never maps to it but maps to a company filing reports with it.

    A combined report's cover page often does not say which registrant lists a security, so each
    of them sights it: a utility's subsidiaries sight its common stock. `observed` holds (cik,
    symbol, source), the ticker file's sources being "archive" and "current"; `pairs` the
    co-registrants.
    """
    mapped = observed.filter(pl.col("source") != "cover").select("cik", "symbol").unique()
    contradicted = (
        observed.filter(pl.col("source") == "cover")
        .select("cik", "symbol")
        .unique()
        .join(mapped, on=["cik", "symbol"], how="anti")
        .join(pairs, on="cik")
        .join(mapped.rename({"cik": "other"}), on=["other", "symbol"], how="semi")
        .select("cik", "symbol", pl.lit("cover").alias("source"))
        .unique()
    )
    return observed.join(contradicted, on=["cik", "symbol", "source"], how="anti")


def sightings(
    cover_pages: pl.DataFrame,
    archived_tickers: pl.DataFrame,
    companies: pl.DataFrame,
    snapshot: datetime,
    pairs: pl.DataFrame,
) -> pl.DataFrame:
    """Every sighting of a company with a symbol: (cik, symbol, seen_at, exchange, security_title,
    source), the source being "cover", "archive" or "current"."""
    observed = pl.concat(
        [
            cover_pages.select(
                "cik",
                pl.col("trading_symbol").alias("symbol"),
                pl.col("accepted_at").alias("seen_at"),
                "exchange",
                "security_title",
                pl.lit("cover").alias("source"),
            ),
            archived_tickers.select(
                "cik",
                pl.col("ticker").alias("symbol"),
                pl.col("captured_at").alias("seen_at"),
                pl.lit(None, pl.String).alias("exchange"),
                pl.lit(None, pl.String).alias("security_title"),
                pl.lit("archive").alias("source"),
            ),
            # SEC lists each ticker with its exchange by position.
            companies.with_columns(pl.int_ranges(pl.col("tickers").list.len()).alias("position"))
            .explode("position")
            .drop_nulls("position")
            .with_columns(
                pl.col("tickers").list.get(pl.col("position")).alias("symbol"),
                pl.col("exchanges")
                .list.get(pl.col("position"), null_on_oob=True)
                .alias("exchange"),
            )
            .select(
                "cik",
                "symbol",
                pl.lit(snapshot, pl.Datetime("us", "UTC")).alias("seen_at"),
                "exchange",
                pl.lit(None, pl.String).alias("security_title"),
                pl.lit("current").alias("source"),
            ),
        ]
    ).with_columns(pl.col("symbol").map_elements(normalize_symbol, return_dtype=pl.String))
    return without_co_registrants(observed, pairs)


def build_listings(
    observed: pl.DataFrame,
    stated: pl.DataFrame,
    cover_pages: pl.DataFrame,
    archived_tickers: pl.DataFrame,
    snapshot: datetime,
) -> pl.DataFrame:
    """One row per company and common-equity symbol.

    `observed` holds the sightings, and `stated` the symbols that only an annual report states
    (`cik`, `symbol`, `accepted_at`).
    """
    observed = pl.concat(
        [
            observed,
            stated.drop_nulls("symbol").select(
                "cik",
                pl.col("symbol").map_elements(normalize_symbol, return_dtype=pl.String),
                pl.col("accepted_at").alias("seen_at"),
                pl.lit("report").alias("source"),
            ),
        ],
        how="diagonal",
    )
    siblings = observed.group_by("cik").agg(pl.col("symbol").unique().alias("siblings"))
    equity = observed.join(siblings, on="cik").filter(
        pl.struct("symbol", "security_title", "siblings").map_elements(
            lambda row: is_common_equity(
                row["symbol"], row["security_title"], set(row["siblings"])
            ),
            return_dtype=pl.Boolean,
        )
    )
    seen_at, source = pl.col("seen_at"), pl.col("source")
    stale = (source == "archive") & (seen_at < MAINTAINED_FROM)
    in_ticker_file = (source == "current") | ((source == "archive") & ~stale)
    spans = (
        equity.sort("seen_at")
        .group_by("cik", "symbol")
        .agg(
            seen_at.min().alias("first_seen"),
            seen_at.max().alias("last_seen"),
            pl.len().alias("observations"),
            pl.col("exchange").drop_nulls().last().alias("exchange"),
            pl.col("security_title").drop_nulls().last().alias("security_title"),
            (source == "cover").any().alias("from_cover_pages"),
            (source == "archive").any().alias("from_archive"),
            (source == "current").any().alias("from_current"),
            (source == "report").any().alias("from_reports"),
            seen_at.filter(in_ticker_file).min().alias("in_ticker_file"),
            seen_at.filter(source == "cover").max().alias("on_cover_page"),
            seen_at.filter(stale).min().alias("in_stale_ticker_file"),
            seen_at.filter(source == "report").max().alias("in_annual_report"),
        )
        .with_columns(
            pl.coalesce(
                "in_ticker_file", "on_cover_page", "in_annual_report", "in_stale_ticker_file"
            )
            .dt.date()
            .alias("valid_on"),
            pl.when(pl.col("in_ticker_file").is_not_null())
            .then(pl.lit("ticker_file"))
            .when(pl.col("on_cover_page").is_not_null())
            .then(pl.lit("cover_page"))
            .when(pl.col("in_annual_report").is_not_null())
            .then(pl.lit("annual_report"))
            .otherwise(pl.lit("stale_ticker_file"))
            .alias("valid_on_basis"),
        )
    )
    return (
        with_ends(spans, cover_pages, archived_tickers, snapshot)
        .select(LISTINGS_SCHEMA.keys())
        .cast(pl.Schema(LISTINGS_SCHEMA))
        .sort("cik", "first_seen", "symbol")
    )


def with_ends(
    spans: pl.DataFrame,
    cover_pages: pl.DataFrame,
    archived_tickers: pl.DataFrame,
    snapshot: datetime,
) -> pl.DataFrame:
    """Each symbol with `ended_at`, the first observation after its last sighting: a capture of
    the maintained ticker file, a later cover page of its company, or the snapshot; null for a
    symbol SEC's current list has."""
    captures = (
        archived_tickers.select(pl.col("captured_at").alias("capture"))
        .unique()
        .filter(pl.col("capture") >= MAINTAINED_FROM)
        .sort("capture")
    )
    covers = cover_pages.select("cik", pl.col("accepted_at").alias("cover")).unique().sort("cover")
    later = (
        spans.sort("last_seen")
        .join_asof(
            captures,
            left_on="last_seen",
            right_on="capture",
            strategy="forward",
            allow_exact_matches=False,
        )
        # Both sides are sorted by time, so each company's rows are too.
        .join_asof(
            covers,
            left_on="last_seen",
            right_on="cover",
            by="cik",
            strategy="forward",
            allow_exact_matches=False,
            check_sortedness=False,
        )
    )
    return later.with_columns(
        pl.when(~pl.col("from_current"))
        .then(pl.min_horizontal("capture", "cover", pl.lit(snapshot, pl.Datetime("us", "UTC"))))
        .alias("ended_at")
    )


def company_sightings(context: Context) -> tuple[pl.DataFrame, datetime]:
    """Every sighting of a company with a symbol, and the instant of the submissions snapshot."""
    snapshot_date = context.tables.read("sec_submissions").get_column("snapshot").max()
    if not isinstance(snapshot_date, date):
        raise RuntimeError("no submissions snapshot yet: run the sec_submissions step first")
    snapshot = datetime.combine(snapshot_date, time(), tzinfo=UTC)
    observed = sightings(
        context.tables.read("cover_pages"),
        context.tables.read("archived_tickers"),
        context.tables.read("companies"),
        snapshot,
        co_registrants(context.tables.read("filings").select("accession", "cik", "form")),
    )
    return observed, snapshot


def _listings(context: Context, _: str) -> pl.DataFrame:
    observed, snapshot = company_sightings(context)
    return build_listings(
        observed,
        context.tables.read("stated_tickers"),
        context.tables.read("cover_pages"),
        context.tables.read("archived_tickers"),
        snapshot,
    )


def _fund_tickers(context: Context, partition: str) -> pl.DataFrame:
    content = context.fetch(
        source="sec", key=f"company_tickers_mf/{partition}", url=edgar.FUND_TICKERS_URL
    )
    if content is None:
        raise RuntimeError(f"SEC's fund ticker file was not found at {edgar.FUND_TICKERS_URL}")
    return (
        pl.DataFrame(
            edgar.parse_fund_tickers(content),
            schema={name: FUND_TICKERS_SCHEMA[name] for name in list(FUND_TICKERS_SCHEMA)[1:]},
        )
        .with_columns(
            pl.lit(date.fromisoformat(partition)).alias("snapshot"),
            pl.col("symbol").map_elements(normalize_symbol, return_dtype=pl.String),
        )
        .select(FUND_TICKERS_SCHEMA.keys())
        .unique()
        .sort("symbol", "cik", "class_id")
    )


def _archive_years(_: Context) -> list[str]:
    return [str(year) for year in range(FIRST_ARCHIVE_YEAR, datetime.now(UTC).year + 1)]


def _archived_tickers(context: Context, partition: str) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for timestamp in wayback.monthly_captures(
        context.http, wayback.COMPANY_TICKERS, int(partition)
    ):
        content = context.fetch(
            source="wayback",
            key=f"company_tickers/{timestamp}",
            url=wayback.capture_url(timestamp, wayback.COMPANY_TICKERS),
        )
        if content is None:
            continue
        captured_at = wayback.captured_at(timestamp)
        rows.extend(
            {"captured_at": captured_at, **entry}
            for entry in wayback.parse_company_tickers(content)
        )
    return pl.DataFrame(rows, schema=ARCHIVED_TICKERS_SCHEMA).sort("captured_at", "cik", "ticker")


def _archived_fund_tickers(context: Context, partition: str) -> pl.DataFrame:
    rows: list[dict[str, object]] = []
    for timestamp in wayback.monthly_captures(context.http, edgar.FUND_TICKERS_URL, int(partition)):
        content = context.fetch(
            source="wayback",
            key=f"company_tickers_mf/{timestamp}",
            url=wayback.capture_url(timestamp, edgar.FUND_TICKERS_URL),
        )
        if content is None:
            continue
        captured_at = wayback.captured_at(timestamp)
        rows.extend(
            {"captured_at": captured_at, "cik": entry["cik"], "symbol": entry["symbol"]}
            for entry in edgar.parse_fund_tickers(content)
        )
    return (
        pl.DataFrame(rows, schema=ARCHIVED_FUND_TICKERS_SCHEMA)
        .with_columns(pl.col("symbol").map_elements(normalize_symbol, return_dtype=pl.String))
        .unique()
        .sort("captured_at", "symbol", "cik")
    )


ARCHIVED_TICKERS = Step(
    name="archived_tickers",
    version="1",
    compute=_archived_tickers,
    partitions=_archive_years,
    volatile=True,
    checks=(
        checks.schema(ARCHIVED_TICKERS_SCHEMA),
        checks.not_null("captured_at", "cik", "ticker"),
    ),
)


LISTINGS = Step(
    name="listings",
    version="9",
    compute=_listings,
    partitions=lambda _: ["all"],
    inputs=(
        "cover_pages",
        "archived_tickers",
        "companies",
        "sec_submissions",
        "filings",
        "stated_tickers",
    ),
    checks=(
        checks.schema(LISTINGS_SCHEMA),
        checks.not_null("cik", "symbol", "first_seen", "last_seen", "valid_on"),
        checks.unique("cik", "symbol"),
    ),
)

ARCHIVED_FUND_TICKERS = Step(
    name="archived_fund_tickers",
    version="1",
    compute=_archived_fund_tickers,
    partitions=lambda _: [
        str(year) for year in range(FIRST_FUND_ARCHIVE_YEAR, datetime.now(UTC).year + 1)
    ],
    volatile=True,
    checks=(
        checks.schema(ARCHIVED_FUND_TICKERS_SCHEMA),
        checks.not_null("captured_at", "cik", "symbol"),
    ),
)

FUND_TICKERS = Step(
    name="fund_tickers",
    version="1",
    compute=_fund_tickers,
    partitions=today,
    volatile=True,
    checks=(
        checks.schema(FUND_TICKERS_SCHEMA),
        checks.not_null("snapshot", "cik", "symbol"),
    ),
)

STEPS = (ARCHIVED_TICKERS, ARCHIVED_FUND_TICKERS, FUND_TICKERS, LISTINGS)
