"""Steps that turn SEC EDGAR into the filings, companies, cover-page and XBRL facts tables.

SEC's bulk submissions file lists every filer's filings, but it is rebuilt every night, and one
night's build listed some 52,000 filings that EDGAR never disseminated, test submissions among
them, and gave hundreds of filers' acceptance times four or five hours early. A filing therefore
counts only if EDGAR's full index, the quarterly record of its dissemination feed, lists it for
the same filer, and a file whose acceptance times the Financial Statement Data Sets contradict is
not kept as a snapshot, so every step goes on reading the last one.
"""

import logging
from collections.abc import Callable, Set
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import polars as pl

from disprop import checks
from disprop.documents import decode
from disprop.http import HttpError
from disprop.pipeline import Context, Step, latest, latest_partition, today
from disprop.raw import RawObject
from disprop.sources import edgar
from disprop.tables import Rows, rows_to_frame

log = logging.getLogger(__name__)

# One row per download of a bulk archive; the archive itself is in the raw store.
SNAPSHOT_SCHEMA: dict[str, pl.DataType] = {
    "snapshot": pl.Date(),
    "sha256": pl.String(),
    "size": pl.Int64(),
    "fetched_at": pl.Datetime("us", "UTC"),
}

# One row per quarter of a download of EDGAR's full index; each quarter's file is in the raw store.
FULL_INDEX_SCHEMA: dict[str, pl.DataType] = {
    "snapshot": pl.Date(),
    "quarter": pl.String(),
    "sha256": pl.String(),
    "size": pl.Int64(),
    "fetched_at": pl.Datetime("us", "UTC"),
}

# One row per month of a download of EDGAR's monthly XBRL feed archive; each month's file is in the
# raw store.
XBRL_FEED_SCHEMA: dict[str, pl.DataType] = {
    "snapshot": pl.Date(),
    "month": pl.String(),
    "sha256": pl.String(),
    "size": pl.Int64(),
    "fetched_at": pl.Datetime("us", "UTC"),
}

# One row per filing of the forms in `edgar.FORMS` since 2015 that EDGAR's full index lists;
# `accepted_at` is its Knowledge time.
FILINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "filed": pl.Date(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "report_date": pl.Date(),
    "items": pl.List(pl.String()),
    "primary_document": pl.String(),
    "primary_doc_description": pl.String(),
    "size": pl.Int64(),
    "is_xbrl": pl.Boolean(),
    "is_inline_xbrl": pl.Boolean(),
}

# The state of every filer in `filings` as of the snapshot; former names carry their dates, and
# `first_filed` is the date of the filer's first EDGAR filing, when its names became known.
COMPANIES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "name": pl.String(),
    "entity_type": pl.String(),
    "sic": pl.String(),
    "sic_description": pl.String(),
    "filer_category": pl.String(),
    "fiscal_year_end": pl.String(),
    "state_of_incorporation": pl.String(),
    "tickers": pl.List(pl.String()),
    "exchanges": pl.List(pl.String()),
    "former_names": pl.List(
        pl.Struct({"name": pl.String(), "valid_from": pl.Date(), "valid_to": pl.Date()})
    ),
    "first_filed": pl.Date(),
}

# The securities each annual report lists on its cover page; `accepted_at` is the Knowledge time.
COVER_PAGES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "section": pl.String(),
    "security_title": pl.String(),
    "trading_symbol": pl.String(),
    "exchange": pl.String(),
}

# Every reported value of the concepts in `edgar.XBRL_CONCEPTS`; join `accession` to `filings`
# for the Knowledge time, which is `filed` for filings before 2015.
XBRL_FACTS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "taxonomy": pl.String(),
    "concept": pl.String(),
    "unit": pl.String(),
    "period_start": pl.Date(),
    "period_end": pl.Date(),
    "value": pl.Float64(),
    "accession": pl.String(),
    "fiscal_year": pl.Int32(),
    "fiscal_period": pl.String(),
    "form": pl.String(),
    "filed": pl.Date(),
    "frame": pl.String(),
}


def _single(_: Context) -> list[str]:
    return ["all"]


def _years(_: Context) -> list[str]:
    return [str(year) for year in range(edgar.FIRST_FILING_DATE.year, datetime.now(UTC).year + 1)]


def _store(context: Context, partition: str, url: str, key: str) -> RawObject:
    staging = context.raw.staging_path(f"{partition}-{key.replace('/', '-')}")
    sha256, size = context.http.download(url, staging)
    return context.raw.put_file(
        source="sec", key=key, url=url, file=staging, sha256=sha256, size=size
    )


# The Financial Statement Data Sets give acceptance times to the minute.
ACCEPTANCE_TOLERANCE = timedelta(minutes=1)


def submission_acceptances(archive: Path, ciks: Set[int]) -> pl.DataFrame:
    """The accession and acceptance time of every filing that some filers' documents list."""
    filers: list[int] = []
    accessions: list[str] = []
    accepted: list[str] = []
    for cik, is_main, document in edgar.iter_submission_documents(archive, ciks=ciks):
        columns = edgar.filing_columns(document, is_main)
        listed = columns.get("accessionNumber", [])
        filers.extend([cik] * len(listed))
        accessions.extend(listed)
        accepted.extend(columns.get("acceptanceDateTime", []))
    return pl.DataFrame(
        {"cik": filers, "accession": accessions, "accepted_at": accepted},
        schema={"cik": pl.Int64(), "accession": pl.String(), "accepted_at": pl.String()},
    ).with_columns(
        pl.col("accepted_at").str.to_datetime(
            "%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="us", time_zone="UTC"
        )
    )


def contradicted_acceptances(filings: pl.DataFrame, fsds: pl.DataFrame) -> pl.DataFrame:
    """The filings whose acceptance time differs from the Financial Statement Data Sets' own."""
    recorded = fsds.select("accession", pl.col("accepted_at").alias("fsds_accepted_at"))
    difference = (pl.col("accepted_at") - pl.col("fsds_accepted_at")).abs()
    return filings.join(recorded, on="accession").filter(difference > ACCEPTANCE_TOLERANCE)


def verify_submissions(context: Context, archive: Path, snapshot: str) -> None:
    """Refuse a submissions file whose acceptance times SEC's Data Sets contradict.

    SEC publishes each quarter's Financial Statement Data Sets once, so they keep every XBRL
    filing's acceptance time as EDGAR recorded it, while the bulk file is rebuilt every night. The
    wrong times of one night's build came by whole filer documents, so reading only the documents
    of filers with XBRL filings, about half the file, finds such a build.
    """
    fsds = context.tables.read("fsds_submissions").select("cik", "accession", "accepted_at")
    filers = set(fsds.get_column("cik").unique().to_list())
    contradicted = contradicted_acceptances(submission_acceptances(archive, filers), fsds)
    if contradicted.is_empty():
        return
    example = contradicted.sort("accession").row(0, named=True)
    raise RuntimeError(
        f"SEC's submissions file of {snapshot} gives {contradicted.height} acceptance times of "
        f"{contradicted.get_column('cik').n_unique()} filers that the Financial Statement Data "
        f"Sets contradict, such as {example['accession']} at {example['accepted_at']} instead of "
        f"{example['fsds_accepted_at']}; it is not kept, and the steps go on reading the last one"
    )


# Checks a downloaded file against EDGAR's own record and raises if it must not be kept.
Verify = Callable[[Context, Path, str], None]


def _download(
    url: str, key: str, verify: Verify | None, context: Context, partition: str
) -> pl.DataFrame:
    stored = _store(context, partition, url, key)
    if verify is not None:
        verify(context, context.raw.path(stored.sha256), partition)
    row = {
        "snapshot": date.fromisoformat(partition),
        "sha256": stored.sha256,
        "size": stored.size,
        "fetched_at": stored.fetched_at,
    }
    return pl.DataFrame([row], schema=SNAPSHOT_SCHEMA)


def index_quarters(day: date) -> list[tuple[int, int]]:
    """The quarters from the first filing date's through the one a day falls in."""
    first, last = edgar.FIRST_FILING_DATE, (day.year, (day.month - 1) // 3 + 1)
    quarters = (
        (year, quarter) for year in range(first.year, day.year + 1) for quarter in range(1, 5)
    )
    return [pair for pair in quarters if pair <= last]


def _full_index(context: Context, partition: str) -> pl.DataFrame:
    """Every quarter's full index as of today, since filings can join a past quarter late."""
    rows = []
    for year, quarter in index_quarters(date.fromisoformat(partition)):
        url = edgar.FULL_INDEX_URL.format(year=year, quarter=quarter)
        stored = _store(context, partition, url, f"full-index/{year}/QTR{quarter}/master.gz")
        rows.append(
            {
                "snapshot": date.fromisoformat(partition),
                "quarter": f"{year}q{quarter}",
                "sha256": stored.sha256,
                "size": stored.size,
                "fetched_at": stored.fetched_at,
            }
        )
    return pl.DataFrame(rows, schema=FULL_INDEX_SCHEMA)


def feed_months(day: date) -> list[str]:
    """The months from the first filing date's through the one a day falls in."""
    first = edgar.FIRST_FILING_DATE
    return [
        f"{year}-{month:02d}"
        for year in range(first.year, day.year + 1)
        for month in range(1, 13)
        if (first.year, first.month) <= (year, month) <= (day.year, day.month)
    ]


def is_final(month: str, fetched_at: datetime) -> bool:
    """Whether a copy of a month's XBRL feed was fetched after SEC's last build of the month.

    SEC rebuilds the current month's file every night, the last time in the night the month ends,
    about 03:15 UTC on the first of the next month, so a copy fetched from the second on is final.
    """
    year, number = (int(part) for part in month.split("-"))
    following = date(year + number // 12, number % 12 + 1, 1)
    return fetched_at.date() > following


def _xbrl_feed(context: Context, partition: str) -> pl.DataFrame:
    """Every month's XBRL feed as of today, downloading the months not final in the raw store."""
    months = feed_months(date.fromisoformat(partition))
    rows = []
    for month in months:
        key = f"monthly/xbrlrss-{month}.xml"
        stored = context.raw.latest("sec", key)
        if stored is None or not is_final(month, stored.fetched_at):
            try:
                stored = _store(context, partition, edgar.XBRL_FEED_URL.format(month=month), key)
            except HttpError as error:
                # A month's file appears with its first nightly build; until then SEC answers 403.
                if month != months[-1] or error.status not in (403, 404):
                    raise
                log.info("SEC has not published the XBRL feed of %s yet", month)
                continue
        rows.append(
            {
                "snapshot": date.fromisoformat(partition),
                "month": month,
                "sha256": stored.sha256,
                "size": stored.size,
                "fetched_at": stored.fetched_at,
            }
        )
    return pl.DataFrame(rows, schema=XBRL_FEED_SCHEMA)


def _bulk_download(
    name: str, url: str, key: str, verify: Verify | None = None, inputs: tuple[str, ...] = ()
) -> Step:
    """A daily snapshot of one of EDGAR's nightly bulk archives, kept only if `verify` passes."""
    return Step(
        name=name,
        version="1",
        compute=partial(_download, url, key, verify),
        partitions=today,
        inputs=inputs,
        volatile=True,
        checks=(checks.schema(SNAPSHOT_SCHEMA),),
    )


def snapshot_archive(context: Context, snapshot_step: str) -> Path:
    """The bulk archive of a download step's latest snapshot, in the raw store."""
    snapshot = latest_partition(context, snapshot_step)
    row = context.tables.read(snapshot_step, [snapshot]).row(0, named=True)
    return context.raw.path(row["sha256"])


def _filers(context: Context) -> set[int]:
    return set(context.tables.read("filings").get_column("cik").unique().to_list())


def disseminated(context: Context) -> pl.DataFrame:
    """Each filer's filings that EDGAR disseminated, by the latest download of its full index."""
    files = context.tables.read("sec_full_index", [latest_partition(context, "sec_full_index")])
    return pl.concat(
        edgar.parse_full_index(context.raw.read_bytes(sha256))
        for sha256 in files.get_column("sha256")
    ).unique()


def _filings(context: Context, _: str) -> pl.DataFrame:
    rows = (
        row
        for cik, is_main, document in edgar.iter_submission_documents(
            snapshot_archive(context, "sec_submissions")
        )
        for row in edgar.filing_rows(cik, edgar.filing_columns(document, is_main))
    )
    # A filing can be listed both among a filer's recent filings and on its older-filings page;
    # identical copies are dropped, while conflicting ones still fail the uniqueness check.
    listed = rows_to_frame(rows, FILINGS_SCHEMA).unique(maintain_order=True)
    filings = listed.join(disseminated(context), on=["cik", "accession"], how="semi")
    if filings.height < listed.height:
        log.warning(
            "%d filings in SEC's submissions file are not in EDGAR's full index; left out",
            listed.height - filings.height,
        )
    return filings.sort("accepted_at", "cik", "accession")


def _companies(context: Context, _: str) -> pl.DataFrame:
    # A filer whose company data lists no filing dates is known from its first filing here.
    first_listed = (
        context.tables.read("filings")
        .group_by("cik")
        .agg(pl.col("filed").min().alias("first_listed"))
    )
    documents = edgar.iter_submission_documents(
        snapshot_archive(context, "sec_submissions"),
        main_only=True,
        ciks=set(first_listed.get_column("cik").to_list()),
    )
    rows = (edgar.company_row(cik, document) for cik, _, document in documents)
    return (
        rows_to_frame(rows, COMPANIES_SCHEMA)
        .join(first_listed, on="cik", how="left")
        .with_columns(pl.coalesce("first_filed", "first_listed").alias("first_filed"))
        .select(COMPANIES_SCHEMA.keys())
        .sort("cik")
    )


def fetch_cover_page(context: Context, cik: int, accession: str) -> bytes | None:
    """A filing's rendered cover page, or None if it has none.

    EDGAR renders report pages on demand and answers 502 or 504 while it does, sometimes for
    minutes; a short retry budget defers such pages to the next run instead of holding a worker.
    """
    key, url = f"{accession}/R1.htm", edgar.cover_page_url(cik, accession)
    return context.fetch(source="sec", key=key, url=url, retries=2)


def fetch_filing_index(context: Context, cik: int, accession: str, accepted_at: datetime) -> bytes:
    """A filing's index page, which must state the acceptance time the filings table holds.

    The page is EDGAR's own record of the filing, so a different time means the bulk file was
    wrong on the day the filings table was built, and the filing stops here instead of being timed
    wrong; the Financial Statement Data Sets check only XBRL filings, not 8-Ks and 6-Ks.
    """
    index = context.fetch(
        source="sec",
        key=f"{accession}/{accession}-index.htm",
        url=edgar.filing_index_url(cik, accession),
    )
    if index is None:
        raise RuntimeError(f"{accession} has no index page")
    stated = edgar.filing_accepted_at(decode(index))
    if stated != accepted_at:
        raise RuntimeError(
            f"{accession}: its index page states acceptance at {stated}, the filings table at "
            f"{accepted_at}"
        )
    return index


def year_reports(year: str) -> Rows:
    """The annual reports accepted in a year, as the filings table lists them."""
    start = datetime(int(year), 1, 1, tzinfo=UTC)
    return Rows.of(
        where={"form": edgar.ANNUAL_REPORT_FORMS},
        known="accepted_at",
        since=start,
        at=start.replace(year=start.year + 1) - timedelta(microseconds=1),
        columns=["cik", "accession", "form", "accepted_at", "is_xbrl"],
    )


def _cover_pages(context: Context, partition: str) -> pl.DataFrame:
    reports = (
        context.tables.select("filings", year_reports(partition))
        .filter(pl.col("is_xbrl"))
        .select("cik", "accession", "form", "accepted_at")
        .sort("accession", "cik")
        .unique("accession", keep="first", maintain_order=True)
    )
    context.http  # noqa: B018 - create the shared client before the worker threads use it

    failures: list[str] = []

    def securities(report: dict[str, Any]) -> list[dict[str, Any]]:
        try:
            html = fetch_cover_page(context, report["cik"], report["accession"])
        except HttpError as error:
            log.warning("cover page unavailable: %s", error)
            failures.append(report["accession"])
            return []
        if html is None:
            return []
        return [
            {**report, **security}
            for security in edgar.parse_cover_page(html.decode("utf-8", "replace"))
        ]

    rows: list[dict[str, Any]] = []
    # Four workers reach the SEC rate limit; more only add load that SEC answers with 502s.
    with ThreadPoolExecutor(max_workers=4) as pool:
        for done, found in enumerate(pool.map(securities, reports.iter_rows(named=True)), 1):
            rows.extend(found)
            if done % 1000 == 0:
                log.info("cover pages %s: %d of %d reports", partition, done, reports.height)
    if failures:
        # Fetched pages stay in the raw store, so a rerun retries only these.
        raise RuntimeError(f"{len(failures)} cover pages of {partition} unavailable; rerun later")
    return pl.DataFrame(rows, schema=COVER_PAGES_SCHEMA).sort("accepted_at", "accession")


def _xbrl_facts(context: Context, _: str) -> pl.DataFrame:
    documents = edgar.iter_companyfacts(
        snapshot_archive(context, "sec_companyfacts"), _filers(context)
    )
    rows = (row for cik, document in documents for row in edgar.fact_rows(cik, document))
    return rows_to_frame(rows, XBRL_FACTS_SCHEMA).sort("cik", "concept", "period_end", "filed")


SEC_SUBMISSIONS = _bulk_download(
    "sec_submissions",
    edgar.BULK_SUBMISSIONS_URL,
    "bulkdata/submissions.zip",
    verify=verify_submissions,
    inputs=("fsds_submissions",),
)
SEC_COMPANYFACTS = _bulk_download(
    "sec_companyfacts", edgar.BULK_COMPANYFACTS_URL, "xbrl/companyfacts.zip"
)

SEC_FULL_INDEX = Step(
    name="sec_full_index",
    version="1",
    compute=_full_index,
    partitions=today,
    volatile=True,
    checks=(checks.schema(FULL_INDEX_SCHEMA), checks.unique("quarter")),
)

SEC_XBRL_FEED = Step(
    name="sec_xbrl_feed",
    version="1",
    compute=_xbrl_feed,
    partitions=today,
    volatile=True,
    checks=(checks.schema(XBRL_FEED_SCHEMA), checks.unique("month")),
)

FILINGS = Step(
    name="filings",
    # Bump when the rule for which filings count changes.
    version="2",
    compute=_filings,
    partitions=_single,
    inputs=("sec_submissions", "sec_full_index"),
    reads=latest("sec_submissions", "sec_full_index"),
    checks=(
        checks.schema(FILINGS_SCHEMA),
        checks.not_null("cik", "accession", "form", "filed", "accepted_at"),
        checks.unique("cik", "accession"),
    ),
)

COMPANIES = Step(
    name="companies",
    version="2",
    compute=_companies,
    partitions=_single,
    inputs=("sec_submissions", "filings"),
    reads=latest("sec_submissions"),
    checks=(
        checks.schema(COMPANIES_SCHEMA),
        checks.not_null("cik", "name"),
        checks.unique("cik"),
    ),
)

COVER_PAGES = Step(
    name="cover_pages",
    version="1",
    compute=_cover_pages,
    partitions=_years,
    inputs=("filings",),
    # A year's partition reads only that year's reports, so later filings leave it current.
    reads=lambda _, year: {"filings": year_reports(year)},
    checks=(
        checks.schema(COVER_PAGES_SCHEMA),
        checks.not_null("cik", "accession", "accepted_at", "trading_symbol"),
    ),
)

XBRL_FACTS = Step(
    name="xbrl_facts",
    version="1",
    compute=_xbrl_facts,
    partitions=_single,
    inputs=("sec_companyfacts", "filings"),
    reads=latest("sec_companyfacts"),
    checks=(
        checks.schema(XBRL_FACTS_SCHEMA),
        checks.not_null("cik", "concept", "unit", "period_end", "value", "accession", "filed"),
    ),
)

STEPS = (
    SEC_SUBMISSIONS,
    SEC_COMPANYFACTS,
    SEC_FULL_INDEX,
    SEC_XBRL_FEED,
    FILINGS,
    COMPANIES,
    COVER_PAGES,
    XBRL_FACTS,
)
