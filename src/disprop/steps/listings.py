"""The ticker history of each company's listed common equity (spec 3.2).

Observations come from annual-report cover pages, dated by acceptance; from the Internet Archive's
roughly monthly captures of SEC's ticker file since August 2017, dated by capture; and from SEC's
current company data, dated by the submissions snapshot. Alpaca resolves a ticker to its company
as of a date, so one ticker with a date at which it was observed is enough to fetch a company's
whole price history across renames. Debt, preferred shares, warrants, units and rights are
excluded by their cover-page title when one exists and by their symbol otherwise.
"""

import re
from datetime import UTC, date, datetime, time

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.sources import wayback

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
}

# Every ticker in each archived capture of SEC's ticker file; `title` is the company's name.
ARCHIVED_TICKERS_SCHEMA: dict[str, pl.DataType] = {
    "captured_at": pl.Datetime("us", "UTC"),
    "cik": pl.Int64(),
    "ticker": pl.String(),
    "title": pl.String(),
}
FIRST_ARCHIVE_YEAR = 2017

_NOT_COMMON_TITLE = re.compile(
    r"\bnotes?\b|debenture|\bbonds?\b|preferred|preference|warrant|\brights?\b|\bunits?\b"
    r"|subordinated|senior|\bdue\s+(19|20)\d\d|%",
    re.IGNORECASE,
)
# Common units of master limited partnerships are their listed equity.
_COMMON_UNITS = re.compile(r"common units", re.IGNORECASE)
# A class suffix is a single letter after the separator, as in BRK.B; longer suffixes and the
# letters used for preferred shares, warrants, units and rights mark other securities.
_CLASS_SUFFIX = re.compile(r"^[A-Z]{1,5}\.[A-OQSTV-Z]$")
_PLAIN = re.compile(r"^[A-Z]{1,5}$")
# Nasdaq appends W, U or R to a company's four-letter symbol for its warrants, units and rights.
_NASDAQ_DERIVATIVE = re.compile(r"^[A-Z]{4}[WUR]$")


def normalize_symbol(symbol: str) -> str:
    """Upper case, with share classes separated by a dot as Alpaca writes them (BRK.B)."""
    return re.sub(r"[-/ ]", ".", symbol.strip().upper())


def is_common_equity(symbol: str, title: str | None, sibling_symbols: set[str]) -> bool:
    if title and _NOT_COMMON_TITLE.search(title) and not _COMMON_UNITS.search(title):
        return False
    if _NASDAQ_DERIVATIVE.fullmatch(symbol) and symbol[:4] in sibling_symbols:
        return False
    return bool(_PLAIN.fullmatch(symbol) or _CLASS_SUFFIX.fullmatch(symbol))


def build_listings(
    cover_pages: pl.DataFrame,
    archived_tickers: pl.DataFrame,
    companies: pl.DataFrame,
    snapshot: datetime,
) -> pl.DataFrame:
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
    siblings = observed.group_by("cik").agg(pl.col("symbol").unique().alias("siblings"))
    equity = observed.join(siblings, on="cik").filter(
        pl.struct("symbol", "security_title", "siblings").map_elements(
            lambda row: is_common_equity(
                row["symbol"], row["security_title"], set(row["siblings"])
            ),
            return_dtype=pl.Boolean,
        )
    )
    return (
        equity.sort("seen_at")
        .group_by("cik", "symbol")
        .agg(
            pl.col("seen_at").min().alias("first_seen"),
            pl.col("seen_at").max().alias("last_seen"),
            pl.len().alias("observations"),
            pl.col("exchange").drop_nulls().last().alias("exchange"),
            pl.col("security_title").drop_nulls().last().alias("security_title"),
            (pl.col("source") == "cover").any().alias("from_cover_pages"),
            (pl.col("source") == "archive").any().alias("from_archive"),
            (pl.col("source") == "current").any().alias("from_current"),
        )
        .select(LISTINGS_SCHEMA.keys())
        .cast(pl.Schema(LISTINGS_SCHEMA))
        .sort("cik", "first_seen", "symbol")
    )


def _listings(context: Context, _: str) -> pl.DataFrame:
    snapshot_date = context.tables.read("sec_submissions").get_column("snapshot").max()
    if not isinstance(snapshot_date, date):
        raise RuntimeError("no submissions snapshot yet: run the sec_submissions step first")
    snapshot = datetime.combine(snapshot_date, time(), tzinfo=UTC)
    return build_listings(
        context.tables.read("cover_pages"),
        context.tables.read("archived_tickers"),
        context.tables.read("companies"),
        snapshot,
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
    version="1",
    compute=_listings,
    partitions=lambda _: ["all"],
    inputs=("cover_pages", "archived_tickers", "companies", "sec_submissions"),
    checks=(
        checks.schema(LISTINGS_SCHEMA),
        checks.not_null("cik", "symbol", "first_seen", "last_seen"),
        checks.unique("cik", "symbol"),
    ),
)

STEPS = (ARCHIVED_TICKERS, LISTINGS)
