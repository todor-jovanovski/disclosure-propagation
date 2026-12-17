"""Filings since the latest SEC snapshot, as EDGAR disseminates them (spec 15, ADR-0025).

The filings table comes from SEC's nightly bulk file, whose builds are checked before one is kept
(spec 3.3), so it ends at the last snapshot kept. `live_filings` carries on from that snapshot's
date, one partition per filing date. While a date is open, the Latest Filings feed says which
8-Ks and 6-Ks to read: `feed_listings` keeps every filing it lists, with when the system first saw
it there, and each one's index page is read, again each cycle until EDGAR has posted it, however
far down the feed it has moved by then. Once EDGAR publishes the date's daily index, it lists every
filing of the forms in `edgar.FORMS`, and the date is closed, so its partition is final. A date
with no daily index, a weekend or a holiday, is closed once a later date has one. Every row is what
the filing's index page states, the record the snapshot checks rest on, so no row depends on the
feed, and a filing is listed once for each of its filers, as in the filings table.

`detected_at` is when the system first fetched the filing's index page, its own Knowledge time,
which measures how late the live system learns of a filing; `via` says whether the feed listed it
or only the daily index did; `listed_at` in `feed_listings` says when the feed first did.
"""

import logging
from collections import defaultdict
from collections.abc import Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from typing import Any

import polars as pl

from disprop import checks
from disprop.documents import decode
from disprop.http import HttpError
from disprop.pipeline import Context, Step, latest_partition
from disprop.sources import edgar, edgar_live
from disprop.steps.sec import FILINGS_SCHEMA

log = logging.getLogger(__name__)

# The forms the feed is polled for during the day: the current reports that hold Events.
LIVE_FORMS = ("8-K", "6-K")
# A filing accepted after 17:30 carries the next business day's date, a holiday weekend away.
DAYS_AHEAD = 4
# A date with no daily index once a later one has one is a weekend or a holiday; EDGAR has never
# been closed this long.
CLOSED_DAYS = 7
FETCH_WORKERS = 4

# A poll reads the feed back past the filings it listed in this last while, so that one EDGAR
# disseminates late, below newer ones, is listed too; the latest seen took 4 minutes.
SETTLE = timedelta(minutes=15)

LIVE_FILINGS_SCHEMA: dict[str, pl.DataType] = {
    **FILINGS_SCHEMA,
    "detected_at": pl.Datetime("us", "UTC"),
    "via": pl.String(),
}
FEED_LISTINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "filed": pl.Date(),
    "listed_at": pl.Datetime("us", "UTC"),
}


def utc_now() -> datetime:
    return datetime.now(UTC)


def eastern_today(now: datetime | None = None) -> date:
    """Today's date where EDGAR keeps its filing dates."""
    return (now or datetime.now(UTC)).astimezone(edgar.EASTERN).date()


def live_days(context: Context, now: datetime | None = None) -> list[str]:
    """The filing dates from the latest snapshot's through those a filing accepted now can carry."""
    start = date.fromisoformat(latest_partition(context, "sec_submissions"))
    end = eastern_today(now) + timedelta(days=DAYS_AHEAD)
    return [(start + timedelta(days=n)).isoformat() for n in range((end - start).days + 1)]


def is_closed(context: Context, day: date) -> bool:
    """Whether a filing date's partition is final: written since its daily index was stored, or,
    for a date without one, once a later date's is stored."""
    written = context.tables.written_at("live_filings", day.isoformat())
    if written is None:
        return False
    own = context.raw.latest("sec", edgar_live.daily_index_key(day))
    if own is not None:
        # A run that stopped between fetching the index and writing the partition left it open.
        return written >= own.fetched_at
    return any(
        context.raw.latest("sec", edgar_live.daily_index_key(day + timedelta(days=n))) is not None
        for n in range(1, CLOSED_DAYS + 1)
    )


def open_days(context: Context, now: datetime | None = None) -> list[str]:
    """The past filing dates whose partitions can still change, or were never built."""
    today = eastern_today(now)
    return [
        day
        for day in live_days(context, now)
        if date.fromisoformat(day) < today and not is_closed(context, date.fromisoformat(day))
    ]


def _published_days(context: Context, day: date) -> set[date]:
    """The filing dates with a daily index in the quarter of `day` and the next one."""
    year, number = edgar_live.quarter(day)
    following = (year + number // 4, number % 4 + 1)
    published: set[date] = set()
    for listed_year, listed_quarter in ((year, number), following):
        url = edgar_live.quarter_listing_url(listed_year, listed_quarter)

        def listing(url: str = url) -> set[date]:
            try:
                return edgar_live.parse_quarter_listing(context.http.get(url).content)
            except HttpError as error:
                # A quarter that has not begun has no listing yet.
                if error.status in (403, 404):
                    return set()
                raise

        published |= context.shared(f"daily_index_listing:{url}", (), listing)
    return published


def _daily_index(context: Context, day: date) -> bytes | None:
    """A filing date's daily index, from the raw store or EDGAR, or None if it has none yet."""
    stored = context.raw.latest("sec", edgar_live.daily_index_key(day))
    if stored is not None:
        return context.raw.read_bytes(stored.sha256)
    if day not in _published_days(context, day):
        return None
    url = edgar_live.daily_index_url(day)
    content = context.http.get(url).content
    key = edgar_live.daily_index_key(day)
    context.raw.put_bytes(source="sec", key=key, url=url, content=content)
    return content


def _has_no_index(context: Context, day: date) -> bool:
    """Whether EDGAR published a later date's daily index but none for this date."""
    return any(published > day for published in _published_days(context, day))


def _index_page(context: Context, cik: int, accession: str) -> tuple[bytes, datetime] | None:
    """A filing's index page and when it was first fetched, or None if EDGAR has not posted it.

    Unlike `Context.fetch`, a missing page is not remembered: it can appear a moment after the
    feed lists its filing.
    """
    key = f"{accession}/{accession}-index.htm"
    stored = context.raw.latest("sec", key)
    if stored is None:
        url = edgar.filing_index_url(cik, accession)
        try:
            content = context.http.get(url).content
        except HttpError as error:
            if error.status == 404:
                log.info("%s has no index page yet", accession)
                return None
            raise
        stored = context.raw.put_bytes(source="sec", key=key, url=url, content=content)
    return context.raw.read_bytes(stored.sha256), stored.fetched_at


def _rows(context: Context, filers: Mapping[str, Iterable[int]], via: str) -> list[dict[str, Any]]:
    """The rows of filings, one for each filer, as their index pages state them.

    `filers` maps each accession to the filers that found it; a filing whose page lists filers
    is listed for those instead, as the daily index lists it.
    """
    context.http  # noqa: B018 - create the shared client before the worker threads use it

    def read(accession: str) -> list[dict[str, Any]]:
        listed = sorted(set(filers[accession]))
        fetched = _index_page(context, listed[0], accession)
        if fetched is None:
            return []
        content, detected_at = fetched
        page = edgar_live.read_index_page(decode(content))
        header = page.header
        if header.form is None or header.filed is None or header.accepted_at is None:
            raise RuntimeError(f"{accession}: its index page lacks its form, date or acceptance")
        return [
            {
                "cik": cik,
                "accession": accession,
                "form": header.form,
                "filed": header.filed,
                "accepted_at": header.accepted_at,
                "report_date": header.report_date,
                "items": list(header.items),
                "primary_document": page.primary_document,
                "primary_doc_description": page.primary_doc_description,
                "size": page.size,
                "is_xbrl": page.is_xbrl,
                "is_inline_xbrl": page.is_inline_xbrl,
                "detected_at": detected_at,
                "via": via,
            }
            for cik in (sorted(page.filers) if via == "feed" and page.filers else listed)
        ]

    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        return [row for rows in pool.map(read, sorted(filers)) for row in rows]


def _known(context: Context) -> set[str]:
    """The accessions every stored partition holds."""
    partitions = context.tables.partitions("live_filings")
    if not partitions:
        return set()
    return set(context.tables.read("live_filings", partitions).get_column("accession"))


def _previous(context: Context, dataset: str, partition: str) -> pl.DataFrame:
    if not context.tables.exists(dataset, partition):
        schema = LIVE_FILINGS_SCHEMA if dataset == "live_filings" else FEED_LISTINGS_SCHEMA
        return pl.DataFrame(schema=schema)
    return context.tables.read(dataset, [partition])


def _listings(context: Context) -> pl.DataFrame:
    """The filings the feed listed on the live dates, as stored."""
    first = live_days(context)[0]
    partitions = [day for day in context.tables.partitions("feed_listings") if day >= first]
    if not partitions:
        return pl.DataFrame(schema=FEED_LISTINGS_SCHEMA)
    return context.tables.read("feed_listings", partitions)


def _scan(context: Context) -> dict[date, list[dict[str, Any]]]:
    """The feed's entries on the live dates that no stored partition lists, by filing date.

    Each form's pages are read newest first until one reaches a filing listed `SETTLE` ago or
    more, one on a closed date, whose daily index lists every filing below it, or one dated before
    the first live date, so a poll usually reads one page a form.
    """
    now = utc_now()
    first = date.fromisoformat(live_days(context)[0])
    listings = _listings(context)
    listed = dict(listings.group_by("accession").agg(pl.col("listed_at").min()).iter_rows())
    closed: dict[date, bool] = {}

    def settled(entry: edgar_live.FeedEntry) -> bool:
        if entry.filed < first:
            return True
        if entry.accession in listed:
            return listed[entry.accession] <= now - SETTLE
        if entry.filed not in closed:
            closed[entry.filed] = is_closed(context, entry.filed)
        return closed[entry.filed]

    found: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for form in LIVE_FORMS:
        for start in range(0, edgar_live.FEED_DEPTH, edgar_live.FEED_PAGE):
            url = edgar_live.latest_filings_url(form, start)
            entries = edgar_live.parse_latest_filings(context.http.get(url).text)
            for entry in entries:
                new = entry.accession not in listed and entry.filed >= first
                if new and entry.form in edgar.FORMS:
                    found[entry.filed].append(
                        {
                            "cik": entry.cik,
                            "accession": entry.accession,
                            "form": entry.form,
                            "filed": entry.filed,
                            "listed_at": now,
                        }
                    )
            if any(settled(entry) for entry in entries) or len(entries) < edgar_live.FEED_PAGE:
                break
    return found


def _feed_listings(context: Context, partition: str) -> pl.DataFrame:
    """A filing date's listings: those stored, and those the feed lists now for the first time."""
    previous = _previous(context, "feed_listings", partition)
    found = context.shared("feed_scan", (), lambda: _scan(context))
    rows = [*previous.iter_rows(named=True), *found.get(date.fromisoformat(partition), [])]
    return (
        pl.DataFrame(rows, schema=FEED_LISTINGS_SCHEMA)
        .unique(["cik", "accession"], keep="first", maintain_order=True)
        .sort("listed_at", "cik", "accession")
    )


def _unread(context: Context) -> dict[date, list[dict[str, Any]]]:
    """The rows of the filings the feed listed on open dates that no stored partition holds, by
    the filing date their index pages state; a filing whose page EDGAR has not posted yet is
    asked for again in the next cycle."""
    listings = _listings(context)
    unread = listings.filter(~pl.col("accession").is_in(sorted(_known(context))))
    open_dates = [day for day in unread["filed"].unique() if not is_closed(context, day)]
    filers: dict[str, list[int]] = defaultdict(list)
    for cik, accession in (
        unread.filter(pl.col("filed").is_in(open_dates)).select("cik", "accession").iter_rows()
    ):
        filers[accession].append(cik)
    by_day: dict[date, list[dict[str, Any]]] = defaultdict(list)
    for row in _rows(context, filers, "feed"):
        by_day[row["filed"]].append(row)
    return by_day


def _frame(rows: list[dict[str, Any]]) -> pl.DataFrame:
    return (
        pl.DataFrame(rows, schema=LIVE_FILINGS_SCHEMA)
        .unique(["cik", "accession"], keep="first", maintain_order=True)
        .sort("accepted_at", "cik", "accession")
    )


def _closed(
    context: Context, day: date, index: pl.DataFrame, previous: pl.DataFrame
) -> list[dict[str, Any]]:
    """A closed date's rows: every filing its daily index lists, found as before; one the feed
    listed counts as found by it, even if its index page came only now."""
    listed = index.filter(pl.col("form").is_in(sorted(edgar.FORMS)), pl.col("filed") == day)
    seen = {(row["cik"], row["accession"]): row for row in previous.iter_rows(named=True)}
    unlisted = set(seen) - set(listed.select("cik", "accession").iter_rows())
    if unlisted:
        # A filing counts only if EDGAR's own index lists it, as in the filings table.
        log.warning("%s: %d filings the feed found are not in the daily index", day, len(unlisted))
    filers: dict[str, list[int]] = defaultdict(list)
    for cik, accession in listed.select("cik", "accession").iter_rows():
        if (cik, accession) not in seen:
            filers[accession].append(cik)
    rows = [row for key, row in seen.items() if key not in unlisted]
    in_feed = set(_previous(context, "feed_listings", day.isoformat()).get_column("accession"))
    by_feed = {accession: ciks for accession, ciks in filers.items() if accession in in_feed}
    by_index = {accession: ciks for accession, ciks in filers.items() if accession not in in_feed}
    for row in [*_rows(context, by_feed, "feed"), *_rows(context, by_index, "daily_index")]:
        if row["filed"] != day:
            raise RuntimeError(
                f"{row['accession']}: the daily index of {day} lists it, its index page says "
                f"it was filed on {row['filed']}"
            )
        rows.append(row)
    return rows


def _live_filings(context: Context, partition: str) -> pl.DataFrame:
    day = date.fromisoformat(partition)
    previous = _previous(context, "live_filings", partition)
    if day < eastern_today():
        index = _daily_index(context, day)
        if index is not None:
            return _frame(_closed(context, day, edgar_live.parse_daily_index(index), previous))
        if _has_no_index(context, day):
            if not previous.is_empty():
                log.warning("%s has no daily index but %d filings", day, previous.height)
            return pl.DataFrame(schema=LIVE_FILINGS_SCHEMA)
    unread = context.shared("unread_listings", (), lambda: _unread(context))
    return _frame([*previous.iter_rows(named=True), *unread.get(day, [])])


FEED_LISTINGS = Step(
    name="feed_listings",
    version="1",
    compute=_feed_listings,
    partitions=live_days,
    # Volatile: the live loop recomputes open dates; it reads its own partitions and the latest
    # snapshot's date, and the inputs only order the run.
    inputs=("sec_submissions",),
    volatile=True,
    checks=(
        checks.schema(FEED_LISTINGS_SCHEMA),
        checks.not_null("cik", "accession", "form", "filed", "listed_at"),
        checks.unique("cik", "accession"),
    ),
)

LIVE_FILINGS = Step(
    name="live_filings",
    # Bump when the rule for which filings count or how they are read changes.
    version="1",
    compute=_live_filings,
    partitions=live_days,
    # Volatile: the live loop recomputes open dates after their listings; it reads its own
    # partitions, the listings and the latest snapshot's date, and the inputs only order the run.
    inputs=("sec_submissions", "feed_listings"),
    volatile=True,
    checks=(
        checks.schema(LIVE_FILINGS_SCHEMA),
        checks.not_null("cik", "accession", "form", "filed", "accepted_at", "detected_at", "via"),
        checks.unique("cik", "accession"),
    ),
)

STEPS = (FEED_LISTINGS, LIVE_FILINGS)
