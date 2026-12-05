"""The Internet Archive's captures of SEC's ticker file, a dated map from tickers to companies.

SEC publishes only the current `company_tickers.json`; the archive holds roughly monthly captures
from August 2017, each mapping every ticker SEC knew at that time to its company's CIK.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any

import orjson

from disprop.http import HttpClient, RateLimit

HOST = "web.archive.org"
# The archive asks for gentle use; one request a second is well within it.
RATE_LIMITS = {HOST: RateLimit(requests=1, per_seconds=1.0)}
COMPANY_TICKERS = "https://www.sec.gov/files/company_tickers.json"
CDX_URL = f"http://{HOST}/cdx/search/cdx"


def monthly_captures(http: HttpClient, url: str, year: int) -> list[str]:
    """Timestamps of successful captures of `url` in `year`, at most one a month."""
    params = {
        "url": url,
        "output": "json",
        "from": str(year),
        "to": str(year),
        "filter": "statuscode:200",
        "collapse": "timestamp:6",
    }
    rows = orjson.loads(http.get(CDX_URL, params=params).content or b"[]")
    return [row[1] for row in rows[1:]]


def capture_url(timestamp: str, url: str) -> str:
    """The capture's original bytes, without the archive's page rewriting."""
    return f"http://{HOST}/web/{timestamp}id_/{url}"


def captured_at(timestamp: str) -> datetime:
    return datetime.strptime(timestamp, "%Y%m%d%H%M%S").replace(tzinfo=UTC)


def parse_company_tickers(content: bytes) -> list[dict[str, Any]]:
    # Some captures start with a UTF-8 byte order mark, which JSON parsers reject.
    document: Mapping[str, Mapping[str, Any]] = orjson.loads(content.removeprefix(b"\xef\xbb\xbf"))
    return [
        {"cik": int(entry["cik_str"]), "ticker": entry["ticker"], "title": entry.get("title")}
        for entry in document.values()
        if entry.get("ticker")
    ]
