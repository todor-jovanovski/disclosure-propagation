"""SEC EDGAR: the nightly bulk file of every filer's submissions history, and EDGAR's own record.

`acceptanceDateTime` in the submissions JSON is UTC: an earnings release accepted at 16:30:23
Eastern on 2 November 2026 appears as 21:30:23Z, matching the filing index page.

The bulk file is rebuilt nightly and has been wrong for days at a time, so it is checked against
EDGAR's own record: the quarterly full index of every filing EDGAR disseminated, the monthly archive
of its XBRL feed, and each filing's index page, which states its acceptance time in Eastern time.
"""

import gzip
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence, Set
from dataclasses import dataclass
from datetime import UTC, date, datetime
from html import unescape
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import orjson
import polars as pl

from disprop.http import RateLimit

# SEC fair access allows 10 requests per second; staying below it leaves room for clock jitter.
SEC_RATE_LIMITS = {
    "www.sec.gov": RateLimit(requests=8, per_seconds=1.0),
    "data.sec.gov": RateLimit(requests=8, per_seconds=1.0),
}
BULK_SUBMISSIONS_URL = "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip"
BULK_COMPANYFACTS_URL = "https://www.sec.gov/Archives/edgar/daily-index/xbrl/companyfacts.zip"
# A quarter's master index of EDGAR's dissemination feed, about 3 MB compressed.
FULL_INDEX_URL = "https://www.sec.gov/Archives/edgar/full-index/{year}/QTR{quarter}/master.gz"
# A month of EDGAR's XBRL feed: every filing with XBRL accepted in it, 5-80 MB of RSS.
XBRL_FEED_URL = "https://www.sec.gov/Archives/edgar/monthly/xbrlrss-{month}.xml"
EASTERN = ZoneInfo("America/New_York")
# The current ticker of every share class of a registered fund, ETFs included.
FUND_TICKERS_URL = "https://www.sec.gov/files/company_tickers_mf.json"

# XBRL concepts used for surprise measures, market capitalization and fundamentals, by taxonomy.
XBRL_CONCEPTS = {
    "us-gaap": (
        "EarningsPerShareBasic",
        "EarningsPerShareDiluted",
        "EarningsPerShareBasicAndDiluted",
        "Revenues",
        "RevenueFromContractWithCustomerExcludingAssessedTax",
        "RevenueFromContractWithCustomerIncludingAssessedTax",
        "SalesRevenueNet",
        "SalesRevenueGoodsNet",
        "SalesRevenueServicesNet",
        "RevenuesNetOfInterestExpense",
        "CommonStockSharesOutstanding",
        "WeightedAverageNumberOfSharesOutstandingBasic",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
    ),
    "ifrs-full": (
        "BasicEarningsLossPerShare",
        "DilutedEarningsLossPerShare",
        "Revenue",
        "RevenueFromContractsWithCustomers",
    ),
    "dei": ("EntityCommonStockSharesOutstanding",),
}
FIRST_FACT_FILED = date(2012, 1, 1)

# Annual and quarterly reports, current reports, and the delisting and deregistration notices
# that end a listing.
FORMS = frozenset(
    {
        "10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A",
        "10-Q", "10-Q/A", "8-K", "8-K/A", "6-K", "6-K/A",
        "25", "25/A", "25-NSE", "25-NSE/A", "15-12B", "15-12G", "15-15D",
    }
)  # fmt: skip
FIRST_FILING_DATE = date(2015, 1, 1)
ANNUAL_REPORT_FORMS = ("10-K", "10-KT", "20-F", "40-F")
# Registrations of depositary shares and their amendments, which state the depositary ratio.
DEPOSITARY_FORMS = frozenset({"F-6", "F-6EF", "F-6 POS", "F-6/A"})

# Cover-page facts that identify a listed security, by their XBRL concept in rendered reports.
_COVER_FIELDS = {
    "dei_Security12bTitle": "security_title",
    "dei_TradingSymbol": "trading_symbol",
    "dei_SecurityExchangeName": "exchange",
}
_CONCEPT = re.compile(r"defref_([^']+)'")
# Axes whose members are the registrants of a combined report.
_ENTITY_AXES = (
    "dei_LegalEntityAxis=",
    "srt_ConsolidatedEntitiesAxis=",
    "us-gaap_ConsolidatedEntitiesAxis=",
)

_FILE_NAME = re.compile(r"CIK(\d{10})(-submissions-\d+)?\.json")


def iter_submission_documents(
    archive_path: Path, *, main_only: bool = False, ciks: Set[int] | None = None
) -> Iterator[tuple[int, bool, dict[str, Any]]]:
    """Yield (CIK, whether it is the filer's main document, parsed JSON) for each document.

    A filer's main document holds its company data and its most recent filings; filers with long
    histories have further documents with older filings only. Documents are filtered by name
    before parsing, which skips most of the archive when only some filers are wanted.
    """
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            match = _FILE_NAME.fullmatch(info.filename)
            if match is None:
                continue
            cik, is_main = int(match.group(1)), match.group(2) is None
            if (main_only and not is_main) or (ciks is not None and cik not in ciks):
                continue
            yield cik, is_main, orjson.loads(archive.read(info))


def iter_companyfacts(
    archive_path: Path, ciks: Set[int] | None = None
) -> Iterator[tuple[int, dict[str, Any]]]:
    """Yield (CIK, parsed company facts) for each filer in the bulk company-facts archive."""
    with zipfile.ZipFile(archive_path) as archive:
        for info in archive.infolist():
            match = _FILE_NAME.fullmatch(info.filename)
            if match is None or match.group(2) is not None:
                continue
            cik = int(match.group(1))
            if ciks is None or cik in ciks:
                yield cik, orjson.loads(archive.read(info))


def fact_rows(cik: int, document: Mapping[str, Any]) -> Iterator[dict[str, Any]]:
    """Every reported value of the concepts in `XBRL_CONCEPTS`, from filings since 2012.

    A value reported again in later filings, for example as a comparative, appears once per filing,
    so as-of queries can choose between the original and later reports.
    """
    facts = document.get("facts", {})
    for taxonomy, concepts in XBRL_CONCEPTS.items():
        for concept in concepts:
            for unit, values in facts.get(taxonomy, {}).get(concept, {}).get("units", {}).items():
                for value in values:
                    filed = date.fromisoformat(value["filed"])
                    if filed < FIRST_FACT_FILED:
                        continue
                    yield {
                        "cik": cik,
                        "taxonomy": taxonomy,
                        "concept": concept,
                        "unit": unit,
                        "period_start": _optional_date(value.get("start", "")),
                        "period_end": date.fromisoformat(value["end"]),
                        "value": float(value["val"]),
                        "accession": value["accn"],
                        "fiscal_year": value.get("fy"),
                        "fiscal_period": value.get("fp"),
                        "form": value.get("form"),
                        "filed": filed,
                        "frame": value.get("frame"),
                    }


def filing_columns(document: Mapping[str, Any], is_main: bool) -> Mapping[str, list[Any]]:
    """The column-oriented filing list of a document."""
    if is_main:
        return document.get("filings", {}).get("recent", {})
    return document


def filing_rows(cik: int, columns: Mapping[str, list[Any]]) -> Iterator[dict[str, Any]]:
    """Filings of the forms this project uses, filed from 2015 onward."""
    forms = columns.get("form", [])

    def column(name: str, default: object) -> list[Any]:
        return columns.get(name) or [default] * len(forms)

    items, report_dates = column("items", ""), column("reportDate", "")
    documents, descriptions = column("primaryDocument", ""), column("primaryDocDescription", "")
    sizes, xbrl, inline_xbrl = column("size", 0), column("isXBRL", 0), column("isInlineXBRL", 0)
    for index, form in enumerate(forms):
        if form not in FORMS:
            continue
        filed = date.fromisoformat(columns["filingDate"][index])
        if filed < FIRST_FILING_DATE:
            continue
        yield {
            "cik": cik,
            "accession": columns["accessionNumber"][index],
            "form": form,
            "filed": filed,
            "accepted_at": _timestamp(columns["acceptanceDateTime"][index]),
            "report_date": _optional_date(report_dates[index]),
            "items": [item for item in items[index].split(",") if item],
            "primary_document": documents[index] or None,
            "primary_doc_description": descriptions[index] or None,
            "size": sizes[index],
            "is_xbrl": bool(xbrl[index]),
            "is_inline_xbrl": bool(inline_xbrl[index]),
        }


def in_scope(form: str, filing_date: str) -> bool:
    """Whether the project uses a filing: a form of `FORMS` filed from 2015, or a depositary
    registration of any date."""
    if form in DEPOSITARY_FORMS:
        return True
    return form in FORMS and filing_date >= FIRST_FILING_DATE.isoformat()


# The listing fields that EDGAR sets when it accepts a filing, as the submissions file names them.
HEADER_COLUMNS = ("form", "filingDate", "acceptanceDateTime", "reportDate", "items")


@dataclass(frozen=True)
class Header:
    """What EDGAR records of a filing when it accepts it, as a listing or its index page gives it.

    The index page states the acceptance time in Eastern time; it is held as UTC.
    """

    form: str | None
    filed: date | None
    accepted_at: datetime | None
    report_date: date | None
    items: tuple[str, ...]

    @classmethod
    def of_listing(cls, fields: Sequence[str]) -> "Header":
        """The header of a listing's `HEADER_COLUMNS` values."""
        form, filed, accepted, report, items = fields
        return cls(
            form=form or None,
            filed=_optional_date(filed),
            accepted_at=_timestamp(accepted) if accepted else None,
            report_date=_optional_date(report),
            items=tuple(item for item in items.split(",") if item),
        )


def listing_headers(columns: Mapping[str, list[Any]]) -> Iterator[tuple[str, tuple[str, ...]]]:
    """Each listed filing's accession number and `HEADER_COLUMNS` values, as the file gives them."""
    accessions = columns.get("accessionNumber", [])
    values = [columns.get(name) or [""] * len(accessions) for name in HEADER_COLUMNS]
    return zip(accessions, zip(*values, strict=True), strict=True)


def changed_listings(
    previous: Path, current: Path
) -> Iterator[tuple[int, str, tuple[str, ...], tuple[str, ...]]]:
    """Each filing two submissions files list for the same filer with different header values.

    Yields the CIK, the accession number and both files' `HEADER_COLUMNS` values. Only documents
    whose content differs are read: a listing moves between a filer's documents only by changing
    both, and a filing a document lists twice is compared by each of its current values.
    """
    with zipfile.ZipFile(previous) as before, zipfile.ZipFile(current) as after:
        old = {info.filename: info for info in before.infolist()}
        new = {info.filename: info for info in after.infolist()}
        changed: dict[int, list[str]] = defaultdict(list)
        for name in sorted(old.keys() | new.keys()):
            match = _FILE_NAME.fullmatch(name)
            if match is None or _same_content(old.get(name), new.get(name)):
                continue
            changed[int(match.group(1))].append(name)
        for cik, names in sorted(changed.items()):
            previous_values = _listed(before, [name for name in names if name in old])
            current_values = _listed(after, [name for name in names if name in new])
            for accession in sorted(previous_values.keys() & current_values.keys()):
                earlier = previous_values[accession]
                for values in sorted(current_values[accession] - earlier):
                    yield cik, accession, min(earlier), values


def _same_content(old: zipfile.ZipInfo | None, new: zipfile.ZipInfo | None) -> bool:
    if old is None or new is None:
        return False
    return (old.CRC, old.file_size) == (new.CRC, new.file_size)


def _listed(archive: zipfile.ZipFile, names: list[str]) -> dict[str, set[tuple[str, ...]]]:
    """The header values of every filing that some documents of one filer list."""
    listed: dict[str, set[tuple[str, ...]]] = defaultdict(set)
    for name in names:
        match = _FILE_NAME.fullmatch(name)
        is_main = match is not None and match.group(2) is None
        columns = filing_columns(orjson.loads(archive.read(name)), is_main)
        for accession, values in listing_headers(columns):
            listed[accession].add(values)
    return listed


def depositary_rows(cik: int, columns: Mapping[str, list[Any]]) -> Iterator[dict[str, Any]]:
    """A filer's depositary share registrations, of any date, since a ratio set long ago holds."""
    forms = columns.get("form", [])
    documents = columns.get("primaryDocument") or [""] * len(forms)
    for index, form in enumerate(forms):
        if form not in DEPOSITARY_FORMS:
            continue
        yield {
            "cik": cik,
            "accession": columns["accessionNumber"][index],
            "form": form,
            "accepted_at": _timestamp(columns["acceptanceDateTime"][index]),
            "primary_document": documents[index] or None,
        }


def first_filed(document: Mapping[str, Any]) -> date | None:
    """The date of a filer's first EDGAR filing: the oldest of its recent filings and pages."""
    filings = document.get("filings", {})
    dates = [
        *filings.get("recent", {}).get("filingDate", []),
        *(page.get("filingFrom") for page in filings.get("files", [])),
    ]
    return min((date.fromisoformat(value) for value in dates if value), default=None)


def company_row(cik: int, document: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "cik": cik,
        "name": document.get("name") or None,
        "entity_type": document.get("entityType") or None,
        "sic": document.get("sic") or None,
        "sic_description": document.get("sicDescription") or None,
        "filer_category": document.get("category") or None,
        "fiscal_year_end": document.get("fiscalYearEnd") or None,
        "state_of_incorporation": document.get("stateOfIncorporation") or None,
        "tickers": [ticker for ticker in document.get("tickers", []) if ticker],
        "exchanges": list(document.get("exchanges", [])),
        "former_names": [
            {
                "name": former["name"],
                "valid_from": _timestamp(former["from"]).date() if former.get("from") else None,
                "valid_to": _timestamp(former["to"]).date() if former.get("to") else None,
            }
            for former in document.get("formerNames", [])
        ],
        "first_filed": first_filed(document),
    }


def parse_fund_tickers(content: bytes) -> list[dict[str, Any]]:
    """Rows of SEC's fund ticker file, which lists its columns once and then every class."""
    # Archived captures may start with a UTF-8 byte order mark, which JSON parsers reject.
    document: Mapping[str, Any] = orjson.loads(content.removeprefix(b"\xef\xbb\xbf"))
    fields = [str(name) for name in document["fields"]]
    named = (dict(zip(fields, values, strict=True)) for values in document["data"])
    return [
        {
            "cik": int(row["cik"]),
            "series_id": row.get("seriesId") or None,
            "class_id": row.get("classId") or None,
            "symbol": row["symbol"],
        }
        for row in named
        if row.get("symbol")
    ]


def filing_folder_url(cik: int, accession: str) -> str:
    return f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/"


def cover_page_url(cik: int, accession: str) -> str:
    """EDGAR's rendering of an XBRL filing's first report, which is its cover page."""
    return filing_folder_url(cik, accession) + "R1.htm"


def filing_index_url(cik: int, accession: str) -> str:
    """The index page listing a filing's documents with their types."""
    return filing_folder_url(cik, accession) + f"{accession}-index.htm"


# A full-index line: CIK, company name, form type, filing date and the submission's text file,
# which is named after the accession number.
_INDEX_ENTRY = (
    r"^(?P<cik>\d+)\|.*\|(?P<form>[^|]*)\|(?P<filed>\d{4}-\d{2}-\d{2})"
    r"\|edgar/data/\d+/(?P<accession>\d{10}-\d{2}-\d{6})\.txt$"
)


def parse_full_index(archive: bytes) -> pl.DataFrame:
    """The filings of one quarter's master index, once for each filer of a filing."""
    text = gzip.decompress(archive).decode("latin-1")
    return (
        pl.DataFrame({"line": [text]})
        .select(pl.col("line").str.split("\n").explode().str.extract_groups(_INDEX_ENTRY))
        .unnest("line")
        .drop_nulls()
        .select(
            pl.col("cik").cast(pl.Int64),
            "accession",
            "form",
            pl.col("filed").str.to_date("%Y-%m-%d"),
        )
    )


# Within an item of the XBRL feed, the accession number precedes the acceptance time.
_FEED_ITEM = re.compile(
    rb"<edgar:accessionNumber>([^<]+)</edgar:accessionNumber>.*?"
    rb"<edgar:acceptanceDatetime>(\d{14})</edgar:acceptanceDatetime>",
    re.DOTALL,
)


def parse_xbrl_feed(content: bytes) -> pl.DataFrame:
    """The accession number and acceptance time of every filing in a month of the XBRL feed.

    The feed states acceptance times in Eastern time, to the second. Every item must yield one
    pair, so an item without either field fails instead of pairing with its neighbour's.
    """
    pairs = _FEED_ITEM.findall(content)
    items = content.count(b"<item>")
    if len(pairs) != items:
        raise ValueError(f"{items} items in the XBRL feed, {len(pairs)} with both fields")
    return pl.DataFrame(
        {
            "accession": [accession.decode() for accession, _ in pairs],
            "accepted_at": [stamp.decode() for _, stamp in pairs],
        },
        schema={"accession": pl.String(), "accepted_at": pl.String()},
    ).with_columns(
        pl.col("accepted_at")
        .str.to_datetime(
            "%Y%m%d%H%M%S", time_unit="us", time_zone=EASTERN.key, ambiguous="earliest"
        )
        .dt.convert_time_zone("UTC")
    )


_INFO = re.compile(
    r'<div class="infoHead">([^<]+)</div>\s*<div class="info">(.*?)</div>', re.DOTALL
)
_FORM_NAME = re.compile(r'<div id="formName">\s*<strong>Form (.+?)</strong>', re.DOTALL)
_ITEM = re.compile(r"Item ([^:<]+):")


def filing_header(html: str) -> Header:
    """What a filing's index page states of it."""
    info = {head.strip(): value.strip() for head, value in _INFO.findall(html)}
    form = _FORM_NAME.search(html)
    accepted = info.get("Accepted")
    return Header(
        form=unescape(form.group(1)).strip() if form else None,
        filed=_optional_date(info.get("Filing Date", "")),
        accepted_at=(
            datetime.strptime(accepted, "%Y-%m-%d %H:%M:%S").replace(tzinfo=EASTERN).astimezone(UTC)
            if accepted
            else None
        ),
        report_date=_optional_date(info.get("Period of Report", "")),
        items=tuple(_ITEM.findall(info.get("Items", ""))),
    )


def parse_filing_index(html: str) -> list[dict[str, Any]]:
    """A filing's documents from its index page: sequence, description, name, type and size.

    Inline XBRL documents link through EDGAR's viewer, so the name is the link's text, not its
    target. Documents without a name, such as the full submission text file, are left out.
    """
    parser = _FileTableRows()
    parser.feed(html)
    documents = []
    for cells, links in parser.rows:
        if len(cells) < 5 or not links[2]:
            continue
        documents.append(
            {
                "sequence": int(cells[0]) if cells[0].isdigit() else None,
                "description": cells[1] or None,
                "document": links[2],
                "type": cells[3] or None,
                "size": int(cells[4]) if cells[4].isdigit() else None,
            }
        )
    return documents


_FILER = re.compile(
    r'<span class="companyName">\s*(?P<name>.*?)\s*\((?P<role>[^)]*)\).*?CIK=(?P<cik>\d+)',
    re.DOTALL,
)


def parse_filing_filers(html: str) -> list[tuple[str, int]]:
    """The filers named on a filing's index page, with their names as of the filing."""
    return [
        (unescape(match.group("name")).strip(), int(match.group("cik")))
        for match in _FILER.finditer(html)
        if match.group("role").strip() == "Filer"
    ]


class _FileTableRows(HTMLParser):
    """Collects the rows of an index page's file tables as cell texts and each cell's link text."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[list[str], list[str]]] = []
        self._in_table = False
        self._cells: list[str] | None = None
        self._links: list[str] = []
        self._cell: list[str] | None = None
        self._link: list[str] | None = None
        self._in_link = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "table":
            self._in_table = dict(attrs).get("class") == "tableFile"
        elif not self._in_table:
            return
        elif tag == "tr":
            self._cells, self._links = [], []
        elif tag == "td" and self._cells is not None:
            self._cell, self._link = [], None
        elif tag == "a" and self._cell is not None and self._link is None:
            self._link, self._in_link = [], True

    def handle_endtag(self, tag: str) -> None:
        if tag == "table":
            self._in_table = False
        elif tag == "a":
            self._in_link = False
        elif tag == "td" and self._cell is not None and self._cells is not None:
            self._cells.append(" ".join("".join(self._cell).split()))
            self._links.append("".join(self._link).strip() if self._link is not None else "")
            self._cell, self._link = None, None
        elif tag == "tr" and self._cells is not None:
            if self._cells:
                self.rows.append((self._cells, self._links))
            self._cells = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)
            if self._in_link and self._link is not None:
                self._link.append(data)


def parse_cover_page(html: str) -> list[dict[str, Any]]:
    """The listed securities on a rendered cover page: title, trading symbol, exchange and the
    Central Index Key of the registrant that lists them, where the page states it.

    Filers with several classes of securities report each class in its own section, introduced by
    a row for the class's member of an axis such as StatementClassOfStockAxis and labelled with
    it; filers with one class, and most filings before mandatory cover-page tagging in 2019, report
    one section. A combined report of several registrants (a utility and its subsidiaries, a REIT
    and its operating partnership) gives each registrant after the first its own sections, under
    its member of an entity axis and with its own Central Index Key. The page does not say whose
    the securities of other sections are: Dominion's lists its own common stock under a class of
    stock, Entergy's its subsidiaries' mortgage bonds.
    """
    parser = _ReportRows()
    parser.feed(html)
    sections: dict[tuple[str | None, str], dict[str, Any]] = {}
    registrants: dict[str | None, int] = {}
    current: tuple[str | None, str] = (None, "")
    entity: str | None = None
    for concept, cells in parser.rows:
        if "Axis=" in concept:
            entity = concept if concept.startswith(_ENTITY_AXES) else None
            current = (concept, cells[0] if cells else "")
            continue
        value = next((cell for cell in cells[1:] if cell), None)
        if value is None:
            continue
        if concept == "dei_EntityCentralIndexKey" and value.isdigit() and entity is not None:
            registrants.setdefault(entity, int(value))
            continue
        field = _COVER_FIELDS.get(concept)
        if field is None:
            continue
        section = sections.setdefault(
            current,
            {"section": current[0], "entity": entity, **dict.fromkeys(_COVER_FIELDS.values())},
        )
        if section[field] is None:
            section[field] = value.upper() if field == "trading_symbol" else value
    return [
        {
            "section": section["section"],
            "security_title": section["security_title"],
            "trading_symbol": section["trading_symbol"],
            "exchange": section["exchange"],
            "registrant_cik": registrants.get(section["entity"]),
        }
        for section in sections.values()
        if section["trading_symbol"]
    ]


class _ReportRows(HTMLParser):
    """Collects each table row of a rendered report as its concept and the texts of its cells."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.rows: list[tuple[str, list[str]]] = []
        self._concept: str | None = None
        self._cells: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "tr":
            self._concept, self._cells = None, []
        elif tag == "td" and self._cells is not None:
            self._cell = []
        elif tag == "a" and self._cells is not None and self._concept is None:
            match = _CONCEPT.search(dict(attrs).get("onclick") or "")
            if match:
                self._concept = match.group(1)

    def handle_endtag(self, tag: str) -> None:
        if tag == "td" and self._cell is not None and self._cells is not None:
            self._cells.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._cells is not None:
            if self._concept is not None:
                self.rows.append((self._concept, self._cells))
            self._cells = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _optional_date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None
