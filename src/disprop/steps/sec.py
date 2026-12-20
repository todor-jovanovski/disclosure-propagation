"""Steps that turn SEC EDGAR into the filings, companies, cover-page and XBRL facts tables.

SEC's bulk submissions file lists every filer's filings, but it is rebuilt nightly, and its builds
from 11 December 2026 on listed some 52,000 filings that EDGAR never disseminated, test
submissions among them, and gave dozens of filers' acceptance times four or five hours early. A
filing therefore counts only if EDGAR's full index, the quarterly record of its dissemination
feed, lists it for the same filer, and a file that EDGAR's index pages contradict where it differs
from the XBRL feed or from the last snapshot kept is not kept, neither as a snapshot nor in the
raw store, so every step goes on reading the last one.
"""

import logging
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, fields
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
# `cik` is the registrant that lists the security: in a combined report of several registrants,
# the one the cover page states, else every one of them, once each.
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


def _store(
    context: Context,
    partition: str,
    url: str,
    key: str,
    verify: Callable[[Path], None] | None = None,
) -> RawObject:
    """Download a file into the raw store once `verify` accepts it; a refused file is deleted."""
    staging = context.raw.staging_path(f"{partition}-{key.replace('/', '-')}")
    sha256, size = context.http.download(url, staging)
    if verify is not None:
        try:
            verify(staging)
        except BaseException:
            staging.unlink(missing_ok=True)
            raise
    return context.raw.put_file(
        source="sec", key=key, url=url, file=staging, sha256=sha256, size=size
    )


def xbrl_feed(context: Context, snapshot: str) -> pl.DataFrame:
    """Every filing's acceptance time in the XBRL feed as downloaded on a snapshot's day."""
    if snapshot not in context.tables.partitions("sec_xbrl_feed"):
        raise RuntimeError(f"no XBRL feed of {snapshot} to check against: run sec_xbrl_feed first")
    months = context.tables.read("sec_xbrl_feed", [snapshot])
    return pl.concat(
        [
            edgar.parse_xbrl_feed(context.raw.read_bytes(sha256))
            for sha256 in months.get_column("sha256")
        ],
        how="vertical",
    ).unique()


def submission_acceptances(archive: Path) -> pl.DataFrame:
    """The CIK, accession number and acceptance time of every listing the project uses."""
    filers: list[int] = []
    accessions: list[str] = []
    accepted: list[str] = []
    for cik, is_main, document in edgar.iter_submission_documents(archive):
        for accession, values in edgar.listing_headers(edgar.filing_columns(document, is_main)):
            form, filed, acceptance = values[:3]
            if edgar.in_scope(form, filed):
                filers.append(cik)
                accessions.append(accession)
                accepted.append(acceptance)
    return pl.DataFrame(
        {"cik": filers, "accession": accessions, "accepted_at": accepted},
        schema={"cik": pl.Int64(), "accession": pl.String(), "accepted_at": pl.String()},
    ).with_columns(
        pl.col("accepted_at").str.to_datetime(
            "%Y-%m-%dT%H:%M:%S%.3fZ", time_unit="us", time_zone="UTC"
        )
    )


@dataclass(frozen=True)
class Suspect:
    """A filing whose listing differs from a reference, and the values its page must confirm."""

    cik: int
    accession: str
    claims: Mapping[str, object]
    reference: str


def feed_suspects(listings: pl.DataFrame, feed: pl.DataFrame) -> list[Suspect]:
    """The listings whose acceptance time differs from the XBRL feed's."""
    stated = feed.select("accession", pl.col("accepted_at").alias("feed_accepted_at"))
    differing = listings.join(stated, on="accession").filter(
        pl.col("accepted_at") != pl.col("feed_accepted_at")
    )
    return [
        Suspect(cik, accession, {"accepted_at": accepted_at}, "the XBRL feed")
        for cik, accession, accepted_at in differing.select("cik", "accession", "accepted_at")
        .unique()
        .sort("accession", "cik")
        .rows()
    ]


def changed_suspects(previous: Path, current: Path, reference: str) -> list[Suspect]:
    """The filings the project uses whose header the current file gives differently."""
    suspects = []
    for cik, accession, before, after in edgar.changed_listings(previous, current):
        if not (edgar.in_scope(*before[:2]) or edgar.in_scope(*after[:2])):
            continue
        old, new = edgar.Header.of_listing(before), edgar.Header.of_listing(after)
        claims = {
            field.name: getattr(new, field.name)
            for field in fields(edgar.Header)
            if getattr(new, field.name) != getattr(old, field.name)
        }
        if claims:
            suspects.append(Suspect(cik, accession, claims, reference))
    return suspects


def kept_filing_header(context: Context, accession: str) -> edgar.Header | None:
    """What the latest copy of a filing's index page in the raw store states, if there is one."""
    kept = context.raw.latest("sec", f"{accession}/{accession}-index.htm")
    if kept is None:
        return None
    return edgar.filing_header(decode(context.raw.read_bytes(kept.sha256)))


def current_filing_header(context: Context, cik: int, accession: str) -> edgar.Header | None:
    """What a filing's index page states now, or None if EDGAR has no such page.

    The page is kept as the latest copy, which corpus steps then read.
    """
    url = edgar.filing_index_url(cik, accession)
    try:
        content = context.http.get(url).content
    except HttpError as error:
        if error.status == 404:
            return None
        raise
    context.raw.put_bytes(
        source="sec", key=f"{accession}/{accession}-index.htm", url=url, content=content
    )
    return edgar.filing_header(decode(content))


def contradicted(header: edgar.Header, claims: Mapping[str, object]) -> str | None:
    """The first claimed field a header states otherwise."""
    return next((field for field, value in claims.items() if getattr(header, field) != value), None)


def first_contradiction(
    context: Context, suspects: Iterable[Suspect]
) -> tuple[Suspect, str, object] | None:
    """The first suspect whose index page states another value, with the field and that value.

    A kept copy of the page that agrees confirms a suspect, so that a lasting error of a reference
    costs one request; any other suspect is settled by the page as EDGAR serves it now, since SEC
    can correct a filing after a copy was kept. A filing EDGAR has no page for cannot contradict.
    """
    for suspect in suspects:
        kept = kept_filing_header(context, suspect.accession)
        if kept is not None and contradicted(kept, suspect.claims) is None:
            continue
        page = current_filing_header(context, suspect.cik, suspect.accession)
        if page is None:
            continue
        field = contradicted(page, suspect.claims)
        if field is not None:
            return suspect, field, getattr(page, field)
    return None


def previous_snapshot(context: Context, snapshot: str) -> str | None:
    """The latest submissions snapshot kept before a day's."""
    earlier = [kept for kept in context.tables.partitions("sec_submissions") if kept < snapshot]
    return earlier[-1] if earlier else None


def verify_submissions(context: Context, archive: Path, snapshot: str) -> None:
    """Refuse a submissions file that EDGAR's own record contradicts.

    Two references point at suspect filings: the XBRL feed, whose monthly archive states each XBRL
    filing's acceptance time, and the last snapshot kept, since what EDGAR records of a filing when
    it accepts it does not change. Either can be wrong itself, the feed for a day of 2019 and the
    snapshot for a filing SEC has since corrected, so each suspect's index page settles it: a page
    that states another value refuses the file, while pages that agree keep it. Only filings the
    project uses are checked, so that a lasting fault in other filings cannot hold back every
    later snapshot.
    """
    suspects = feed_suspects(submission_acceptances(archive), xbrl_feed(context, snapshot))
    previous = previous_snapshot(context, snapshot)
    if previous is not None:
        kept = context.tables.read("sec_submissions", [previous]).row(0, named=True)
        reference = f"the snapshot of {previous}"
        suspects += changed_suspects(context.raw.path(kept["sha256"]), archive, reference)
    if not suspects:
        return
    references = " and ".join(dict.fromkeys(suspect.reference for suspect in suspects))
    filings = len({(suspect.cik, suspect.accession) for suspect in suspects})
    filers = len({suspect.cik for suspect in suspects})
    contradiction = first_contradiction(context, suspects)
    if contradiction is None:
        log.info(
            "%d filings of %d filers differ from %s, and their index pages confirm the file",
            filings,
            filers,
            references,
        )
        return
    suspect, field, stated = contradiction
    raise RuntimeError(
        f"SEC's submissions file of {snapshot} differs from {references} in {filings} filings "
        f"of {filers} filers, and EDGAR's index page of {suspect.accession} states {field} "
        f"{stated}, not {suspect.claims[field]}; it is not kept, and the steps go on reading the "
        "last one"
    )


# Checks a downloaded file against EDGAR's own record and raises if it must not be kept.
Verify = Callable[[Context, Path, str], None]


def _download(
    url: str, key: str, verify: Verify | None, context: Context, partition: str
) -> pl.DataFrame:
    # A refused file is not kept in the raw store either: it builds no table, and SEC has rebuilt
    # a faulty file for days, at 1.6 GB a build.
    check = None if verify is None else lambda archive: verify(context, archive, partition)
    stored = _store(context, partition, url, key, check)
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


# The day of the month by which SEC has published the month's XBRL feed.
FEED_PUBLISHED_BY = 7


def _xbrl_feed(context: Context, partition: str) -> pl.DataFrame:
    """Every month's XBRL feed as of today, downloading the months not final in the raw store."""
    day = date.fromisoformat(partition)
    months = feed_months(day)
    rows = []
    for month in months:
        key = f"monthly/xbrlrss-{month}.xml"
        stored = context.raw.latest("sec", key)
        if stored is None or not is_final(month, stored.fetched_at):
            try:
                stored = _store(context, partition, edgar.XBRL_FEED_URL.format(month=month), key)
            except HttpError as error:
                # A month's file appears with the nightly build of its first filing day, which
                # comes by the fourth; until then SEC answers 403.
                unpublished = month == months[-1] and day.day <= FEED_PUBLISHED_BY
                if not unpublished or error.status not in (403, 404):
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
    """Each filer's filings that EDGAR disseminated, with their form and filing date, by the latest
    download of its full index."""
    files = context.tables.read("sec_full_index", [latest_partition(context, "sec_full_index")])
    return pl.concat(
        edgar.parse_full_index(context.raw.read_bytes(sha256))
        for sha256 in files.get_column("sha256")
    ).unique()


def _filings(context: Context, _: str) -> pl.DataFrame:
    snapshot = date.fromisoformat(latest_partition(context, "sec_submissions"))
    indexed = latest_partition(context, "sec_full_index")
    if date.fromisoformat(indexed) < snapshot:
        # An older index lacks the file's newest filings, which would be left out as phantoms.
        raise RuntimeError(
            f"EDGAR's full index of {indexed} is older than the submissions file of {snapshot}: "
            "run sec_full_index first"
        )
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
    index = disseminated(context)
    filings = listed.join(index, on=["cik", "accession"], how="semi")
    if filings.height < listed.height:
        log.warning(
            "%d filings in SEC's submissions file are not in EDGAR's full index; left out",
            listed.height - filings.height,
        )
    # A build can also drop filings; they are reported rather than refused, since SEC may never
    # list them again and a refusal would then hold back every later snapshot. The index can be
    # newer than the file, which holds the filings dated before the day it was downloaded.
    unlisted = index.filter(
        pl.col("form").is_in(sorted(edgar.FORMS)),
        pl.col("filed").is_between(edgar.FIRST_FILING_DATE, snapshot, closed="left"),
    ).join(listed, on=["cik", "accession"], how="anti")
    if not unlisted.is_empty():
        log.warning(
            "%d filings in EDGAR's full index are not in SEC's submissions file, such as %s",
            unlisted.height,
            ", ".join(unlisted.sort("accession").get_column("accession").head(3)),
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
    wrong; the snapshot check misses a filing without XBRL whose time is wrong when first listed.
    """
    index = context.fetch(
        source="sec",
        key=f"{accession}/{accession}-index.htm",
        url=edgar.filing_index_url(cik, accession),
    )
    if index is None:
        raise RuntimeError(f"{accession} has no index page")
    stated = edgar.filing_header(decode(index)).accepted_at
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
    filed = context.tables.select("filings", year_reports(partition)).filter(pl.col("is_xbrl"))
    registrants = dict(filed.group_by("accession").agg(pl.col("cik").unique().sort()).iter_rows())
    reports = (
        filed.select("cik", "accession", "form", "accepted_at")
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
        rows = []
        for security in edgar.parse_cover_page(html.decode("utf-8", "replace")):
            stated = security.pop("registrant_cik")
            for cik in [stated] if stated else registrants[report["accession"]]:
                rows.append({**report, **security, "cik": cik})
        return rows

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
    # It also reads its own last snapshot, to compare the new file with it.
    inputs=("sec_xbrl_feed",),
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
    # Bump when the parsing of cover pages changes.
    version="2",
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
