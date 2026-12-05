"""SEC EDGAR: the nightly bulk file of every filer's submissions history.

`acceptanceDateTime` in the submissions JSON is UTC: an earnings release accepted at 16:30:23
Eastern on 2 November 2026 appears as 21:30:23Z, matching the filing index page.
"""

import re
import zipfile
from collections.abc import Iterator, Mapping, Set
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import orjson

from disprop.http import RateLimit

# SEC fair access allows 10 requests per second; staying below it leaves room for clock jitter.
SEC_RATE_LIMITS = {
    "www.sec.gov": RateLimit(requests=8, per_seconds=1.0),
    "data.sec.gov": RateLimit(requests=8, per_seconds=1.0),
}
BULK_SUBMISSIONS_URL = "https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip"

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
    }


def _timestamp(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)


def _optional_date(value: str) -> date | None:
    return date.fromisoformat(value) if value else None
