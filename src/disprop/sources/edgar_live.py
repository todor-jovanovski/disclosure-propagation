"""EDGAR as filings arrive: the Latest Filings feed and the daily index (spec 15, ADR-0025).

The feed lists the newest filings of a form type, newest first, a page of 100 at a time, and pages
reach back about a thousand filings; each entry states the filing date and the items. The daily
index lists every filing disseminated with a filing date, once for each filer, and EDGAR publishes
it the evening that date ends, about 22:00 Eastern; until then it answers 403. Neither is a
filing's record: its index page is (spec 3.3), so both only say which index pages to read.
"""

import logging
import re
from dataclasses import dataclass
from datetime import date
from html import unescape
from typing import Any

import orjson
import polars as pl

from disprop.sources.edgar import Header, filing_header, parse_filing_filers, parse_filing_index

log = logging.getLogger(__name__)

LATEST_FILINGS_URL = (
    "https://www.sec.gov/cgi-bin/browse-edgar?action=getcurrent&type={form}"
    "&owner=include&start={start}&count={count}&output=atom"
)
FEED_PAGE = 100
# Pages starting this far back come back empty.
FEED_DEPTH = 1000
DAILY_INDEX_ROOT = "https://www.sec.gov/Archives/edgar/daily-index"

_ENTRY = re.compile(r"<entry>(.*?)</entry>", re.DOTALL)
_TITLE = re.compile(r"<title>(.*?)</title>", re.DOTALL)
_TERM = re.compile(r'<category[^>]*label="form type"[^>]*term="([^"]+)"')
_ACCESSION = re.compile(r"accession-number=(\d{10}-\d{2}-\d{6})")
_FILED = re.compile(r"Filed:&lt;/b&gt;\s*(\d{4}-\d{2}-\d{2})")
# "8-K - NVIDIA CORP (0001045810) (Filer)": the filer's CIK and its role in the filing.
_FILER = re.compile(r"\((\d{10})\)\s*\(([^)]*)\)\s*$")
# A daily master index line: CIK, company name, form type, filing date (YYYYMMDD) and the
# submission's text file, which is named after the accession number.
_INDEX_ENTRY = (
    r"^(?P<cik>\d+)\|.*\|(?P<form>[^|]*)\|(?P<filed>\d{8})"
    r"\|edgar/data/\d+/(?P<accession>\d{10}-\d{2}-\d{6})\.txt$"
)
_DAY_FILE = re.compile(r"^master\.(\d{8})\.idx$")


@dataclass(frozen=True)
class FeedEntry:
    cik: int
    accession: str
    form: str
    filed: date
    role: str


def latest_filings_url(form: str, start: int) -> str:
    return LATEST_FILINGS_URL.format(form=form, start=start, count=FEED_PAGE)


def parse_latest_filings(atom: str) -> list[FeedEntry]:
    """The entries of a Latest Filings page, newest first.

    An entry that lacks a field is skipped, since the daily index lists its filing anyway, unless
    none of the page's entries can be read, as when the feed's format changed.
    """
    bodies = _ENTRY.findall(atom)
    entries = []
    for body in bodies:
        title, term = _TITLE.search(body), _TERM.search(body)
        accession, filed = _ACCESSION.search(body), _FILED.search(body)
        filer = _FILER.search(unescape(title.group(1)).strip()) if title else None
        if not (term and accession and filed and filer):
            log.warning("a Latest Filings entry lacks a field: %r", body[:200])
            continue
        entries.append(
            FeedEntry(
                cik=int(filer.group(1)),
                accession=accession.group(1),
                form=unescape(term.group(1)),
                filed=date.fromisoformat(filed.group(1)),
                role=filer.group(2).strip(),
            )
        )
    if bodies and not entries:
        raise ValueError(f"no Latest Filings entry could be read: {bodies[0][:200]!r}")
    return entries


def quarter(day: date) -> tuple[int, int]:
    return day.year, (day.month - 1) // 3 + 1


def daily_index_url(day: date) -> str:
    year, number = quarter(day)
    return f"{DAILY_INDEX_ROOT}/{year}/QTR{number}/master.{day:%Y%m%d}.idx"


def daily_index_key(day: date) -> str:
    """The daily index's key in the raw store."""
    year, number = quarter(day)
    return f"daily-index/{year}/QTR{number}/master.{day:%Y%m%d}.idx"


def quarter_listing_url(year: int, number: int) -> str:
    """The listing of a quarter's daily index files, as JSON."""
    return f"{DAILY_INDEX_ROOT}/{year}/QTR{number}/index.json"


def parse_quarter_listing(content: bytes) -> set[date]:
    """The filing dates a quarter's listing has a daily master index for."""
    items: list[dict[str, Any]] = orjson.loads(content)["directory"]["item"]
    days = set()
    for item in items:
        match = _DAY_FILE.match(item.get("name", ""))
        if match:
            stamp = match.group(1)
            days.add(date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:])))
    return days


def parse_daily_index(content: bytes) -> pl.DataFrame:
    """The filings of one day's master index, once for each filer of a filing."""
    text = content.decode("latin-1")
    return (
        pl.DataFrame({"line": [text]})
        .select(pl.col("line").str.split("\n").explode().str.strip_chars_end("\r"))
        .select(pl.col("line").str.extract_groups(_INDEX_ENTRY))
        .unnest("line")
        .drop_nulls()
        .select(
            pl.col("cik").cast(pl.Int64),
            "accession",
            "form",
            pl.col("filed").str.to_date("%Y%m%d"),
        )
    )


@dataclass(frozen=True)
class IndexPage:
    """What a filing's index page states of it: its header, its filers and its documents."""

    header: Header
    filers: tuple[int, ...]
    primary_document: str | None
    primary_doc_description: str | None
    size: int | None
    is_xbrl: bool
    is_inline_xbrl: bool


def read_index_page(html: str) -> IndexPage:
    documents = parse_filing_index(html)
    primary = next((document for document in documents if document["sequence"] == 1), None)
    submission = next(
        (document for document in documents if document["document"].endswith(".txt")), None
    )
    return IndexPage(
        header=filing_header(html),
        filers=tuple(cik for _, cik in parse_filing_filers(html)),
        primary_document=primary["document"] if primary else None,
        primary_doc_description=primary["description"] if primary else None,
        size=submission["size"] if submission else None,
        is_xbrl=any((document["type"] or "").startswith("EX-101") for document in documents),
        is_inline_xbrl="iXBRL" in html,
    )
