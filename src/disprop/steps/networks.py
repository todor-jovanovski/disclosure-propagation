"""Baseline networks (spec 5.7): the return-correlation partners per Source Event, and the
product-similarity peers of each month from the words of 10-K business descriptions.

Each 10-K's description words are a partition of their own, so a new report adds one; a year's
network reads the descriptions of the 15 months before it and its own, and is computed per corpus,
since only the full corpus holds every firm's descriptions and the others serve as checks.
"""

from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop import checks
from disprop.baseline_networks import (
    LEAD_SESSIONS,
    WINDOW_SESSIONS,
    return_matrix,
    top_partners,
)
from disprop.documents import Block
from disprop.network import RENEWAL_MONTHS, add_months
from disprop.pipeline import Context, Read, Step
from disprop.product_similarity import (
    BUSINESS_WORDS_SCHEMA,
    PRODUCT_PEERS_SCHEMA,
    current_reports,
    description_words,
    month_ends,
    month_peers,
)
from disprop.sources.edgar import EASTERN
from disprop.steps.annual_reports import report_lookup
from disprop.tables import Rows

# Hoberg and Phillips read 10-Ks; a 20-F or 40-F has no Item 1.
DESCRIPTION_FORMS = ("10-K", "10-KT")
BUSINESS_SECTION = "1"
# The first year whose every month has 15 months of 10-Ks before it, from 2015.
FIRST_NETWORK_YEAR = 2016

CORRELATION_PARTNERS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    # The last session of the correlation window, 21 sessions before an Event's Day 0.
    "as_of": pl.Date(),
    "partner": pl.Int64(),
    "rank": pl.Int32(),
    "correlation": pl.Float64(),
}


def correlation_partners(returns: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Each Source's most correlated companies as of 21 sessions before each Event's Day 0.

    `returns` holds the Universe's (cik, session, ret); `events` (cik, day0).
    """
    sessions, ciks, matrix = return_matrix(returns)
    row_of = {session: row for row, session in enumerate(sessions)}
    column_of = {cik: column for column, cik in enumerate(ciks)}
    sources_by_end: dict[int, set[int]] = defaultdict(set)
    for cik, day0 in events.select("cik", "day0").unique().iter_rows():
        row, column = row_of.get(day0), column_of.get(cik)
        if row is None or column is None or row - LEAD_SESSIONS < WINDOW_SESSIONS - 1:
            continue
        sources_by_end[row - LEAD_SESSIONS].add(column)
    found = []
    for end, sources in sorted(sources_by_end.items()):
        window = matrix[end - WINDOW_SESSIONS + 1 : end + 1]
        found.extend(
            {
                "cik": ciks[source],
                "as_of": sessions[end],
                "partner": ciks[partner],
                "rank": rank,
                "correlation": correlation,
            }
            for source, partner, rank, correlation in top_partners(window, sorted(sources))
        )
    return pl.DataFrame(found, schema=CORRELATION_PARTNERS_SCHEMA)


def _correlation_partners(context: Context, _: str) -> pl.DataFrame:
    returns = (
        pl.scan_parquet(context.tables.glob("universe"))
        .filter(pl.col("in_universe"))
        .select("cik", "session", "ret")
        .collect()
    )
    events = context.tables.read("event_filings").select("cik", "day0")
    return correlation_partners(returns, events).sort("cik", "as_of", "rank")


CORRELATION_PARTNERS = Step(
    name="correlation_partners",
    version="1",
    compute=_correlation_partners,
    partitions=lambda _: ["all"],
    inputs=("universe", "event_filings"),
    checks=(
        checks.schema(CORRELATION_PARTNERS_SCHEMA),
        checks.not_null("cik", "as_of", "partner", "rank", "correlation"),
        checks.unique("cik", "as_of", "partner"),
        checks.in_range("correlation", -1.0001, 1.0001),
    ),
)


def _description_accessions(context: Context) -> list[str]:
    reports = report_lookup(context)
    return [accession for accession, row in reports.items() if row["form"] in DESCRIPTION_FORMS]


def _business_words(context: Context, accession: str) -> pl.DataFrame:
    """A report's description words, from its blocks alone, so every corpus that holds the report
    shares the partition."""
    blocks = (
        context.tables.read("annual_report_blocks", [accession])
        .filter(pl.col("section") == BUSINESS_SECTION)
        .sort("block")
    )
    if blocks.is_empty():
        return pl.DataFrame(schema=BUSINESS_WORDS_SCHEMA)
    report = blocks.row(0, named=True)
    words = description_words(
        Block(row["text"], table=row["table"], bold=row["bold"])
        for row in blocks.iter_rows(named=True)
    )
    return pl.DataFrame(
        [
            {
                "cik": report["cik"],
                "accession": accession,
                "accepted_at": report["accepted_at"],
                "word": word,
                "noun": noun,
                "mentions": mentions,
                "capitalized": capitalized,
            }
            for word, noun, mentions, capitalized in words
        ],
        schema=BUSINESS_WORDS_SCHEMA,
    ).sort("word")


def _network_years(context: Context) -> list[str]:
    corpus = context.settings.corpus
    return [f"{corpus}-{year}" for year in range(FIRST_NETWORK_YEAR, datetime.now(UTC).year + 1)]


def _year(partition: str) -> tuple[str, int]:
    corpus, year = partition.rsplit("-", 1)
    return corpus, int(year)


def _year_descriptions(context: Context, partition: str) -> list[str]:
    """The corpus's 10-Ks that a year's months can read: accepted from 15 months before it."""
    _, year = _year(partition)
    start = add_months(datetime(year, 1, 1, tzinfo=EASTERN), -RENEWAL_MONTHS)
    end = datetime(year + 1, 1, 1, tzinfo=EASTERN)
    reports = report_lookup(context)
    return sorted(
        accession
        for accession, row in reports.items()
        if row["form"] in DESCRIPTION_FORMS and start <= row["accepted_at"] < end
    )


def _year_universe(year: int) -> Rows:
    """The Universe over a year's months, and into the next year's first sessions, which show
    that its last month has closed."""
    return Rows.of(
        known="session",
        since=date(year, 1, 1) - timedelta(days=10),
        at=date(year + 1, 1, 10),
        columns=["cik", "sic", "in_universe"],
    )


def _similarity_reads(context: Context, partition: str) -> dict[str, Read]:
    corpus, year = _year(partition)
    return {
        "annual_reports": [corpus],
        "business_words": _year_descriptions(context, partition),
        "universe": _year_universe(year),
    }


def _product_similarity(context: Context, partition: str) -> pl.DataFrame:
    corpus, year = _year(partition)
    tables = context.tables
    reports = tables.read("annual_reports", [corpus]).filter(
        pl.col("form").is_in(DESCRIPTION_FORMS)
    )
    described = [
        accession
        for accession in _year_descriptions(context, partition)
        if tables.exists("business_words", accession)
    ]
    universe = tables.select("universe", _year_universe(year))
    if not described or universe.is_empty():
        return pl.DataFrame(schema=PRODUCT_PEERS_SCHEMA)
    words = tables.read("business_words", described)
    sessions = universe.get_column("session").unique().sort()
    months = []
    for as_of in month_ends(year, sessions.max()):  # type: ignore[arg-type]
        # The month's last session; a month before the first one lists no firm.
        session = sessions.filter(sessions <= as_of).max()
        listed = universe.filter(
            pl.col("session").eq_missing(pl.lit(session, pl.Date)),
            pl.col("in_universe"),
            pl.col("sic").is_not_null(),
        )
        industries = dict(listed.select("cik", pl.col("sic").str.slice(0, 3)).iter_rows())
        current = current_reports(reports, as_of)
        months.append(month_peers(words.join(current, on=["cik", "accession"]), industries, as_of))
    return pl.concat(months).sort("as_of", "cik", "peer")


BUSINESS_WORDS = Step(
    name="business_words",
    version="2",
    compute=_business_words,
    partitions=_description_accessions,
    # The corpus's reports only name the partitions.
    inputs=("annual_reports", "annual_report_blocks"),
    reads=lambda _, accession: {"annual_reports": [], "annual_report_blocks": [accession]},
    checks=(
        checks.schema(BUSINESS_WORDS_SCHEMA),
        checks.not_null("accession", "word", "noun", "mentions", "capitalized"),
        checks.unique("word"),
    ),
)

PRODUCT_SIMILARITY = Step(
    name="product_similarity",
    version="1",
    compute=_product_similarity,
    partitions=_network_years,
    inputs=("annual_reports", "business_words", "universe"),
    reads=_similarity_reads,
    checks=(
        checks.schema(PRODUCT_PEERS_SCHEMA),
        checks.not_null("as_of", "cik", "peer", "similarity", "threshold"),
        checks.unique("as_of", "cik", "peer"),
    ),
)

STEPS = (CORRELATION_PARTNERS, BUSINESS_WORDS, PRODUCT_SIMILARITY)
