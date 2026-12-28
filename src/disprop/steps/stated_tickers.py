"""The tickers that only a delisted company's annual report states (spec 3.2).

SEC's ticker file of 2017 was a list of 2015 and cover pages were tagged by choice until 2019, so
a company that registered after the one and was gone before the other can be in neither: Broadcom
Ltd, which traded as AVGO from 2016 to 2018, or L3 Technologies. Its annual report says under
which symbol its shares trade, so the last one before the company's delisting notice is read for
that, for every company that filed a notice and that no source names. A report several registrants
filed together is not, since the shares it names can be another's.
"""

import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import polars as pl

from disprop import checks
from disprop.delistings import DELISTING_FORMS
from disprop.documents import document_blocks
from disprop.pipeline import Context, Step
from disprop.sources import edgar
from disprop.steps.listings import company_sightings

ANNUAL_FORMS = ("10-K", "10-KT", "20-F", "40-F")
FETCH_WORKERS = 4
FETCH_RETRIES = 2

STATED_TICKERS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # Null for a report that states none.
    "symbol": pl.String(),
    "quote": pl.String(),
}

_QUOTED = r"[\"'\u201c\u201d\u2018\u2019(\[]*\s*"
_STATED = re.compile(
    r"(?:under|ticker|trading|stock|exchange)\s+(?:the\s+)?(?:\w+\s+){0,3}symbols?\s*"
    r"(?:is|was|of)?\s*[,:]?\s*" + _QUOTED + r"([A-Z]{1,5}(?:[./-][A-Z])?)(?![A-Za-z])"
)
_QUOTE_LENGTH = 200


def stated_symbol(texts: list[str]) -> tuple[str, str] | None:
    """The symbol most often stated in a report's text, with the first statement of it."""
    found = [(match[1], text, match.start()) for text in texts for match in _STATED.finditer(text)]
    if not found:
        return None
    symbol, _ = Counter(symbol for symbol, _, _ in found).most_common(1)[0]
    text, start = next((text, start) for stated, text, start in found if stated == symbol)
    begin = max(0, start - _QUOTE_LENGTH // 2)
    return symbol, text[begin : begin + _QUOTE_LENGTH].strip()


def unnamed_reports(filings: pl.DataFrame, named: pl.Series) -> pl.DataFrame:
    """The last annual report before its delisting notice of each company not in `named`."""
    notices = (
        filings.filter(pl.col("form").is_in(DELISTING_FORMS), ~pl.col("cik").is_in(named.implode()))
        .group_by("cik")
        .agg(pl.col("accepted_at").max().alias("notice"))
    )
    annual = filings.filter(pl.col("form").is_in(ANNUAL_FORMS))
    return (
        annual.filter(pl.col("cik").n_unique().over("accession") == 1)
        .join(notices, on="cik")
        .filter(pl.col("accepted_at") <= pl.col("notice"), pl.col("primary_document") != "")
        .sort("accepted_at")
        .unique("cik", keep="last")
        .select("cik", "accession", "accepted_at", "primary_document")
        .sort("cik")
    )


def _read(context: Context, report: dict[str, Any]) -> dict[str, Any]:
    cik, accession, name = report["cik"], report["accession"], report["primary_document"]
    content = context.fetch(
        source="sec",
        key=f"{accession}/{name}",
        url=edgar.filing_folder_url(cik, accession) + name,
        retries=FETCH_RETRIES,
    )
    blocks = document_blocks(content, name) if content is not None else []
    symbol, quote = stated_symbol([block.text for block in blocks]) or (None, None)
    return {**report, "symbol": symbol, "quote": quote}


def _stated_tickers(context: Context, _: str) -> pl.DataFrame:
    named, _snapshot = company_sightings(context)
    columns = ("cik", "accession", "form", "accepted_at", "primary_document")
    reports = unnamed_reports(
        context.tables.read("filings", columns=columns),
        named.drop_nulls("symbol").get_column("cik").unique(),
    )
    context.http  # noqa: B018 - create the shared client before the worker threads use it
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        rows = list(pool.map(partial(_read, context), reports.iter_rows(named=True)))
    return pl.DataFrame(
        rows, schema=STATED_TICKERS_SCHEMA | {"primary_document": pl.String}
    ).select(STATED_TICKERS_SCHEMA.keys())


STATED_TICKERS = Step(
    name="stated_tickers",
    version="1",
    compute=_stated_tickers,
    partitions=lambda _: ["all"],
    inputs=("filings", "cover_pages", "archived_tickers", "companies", "sec_submissions"),
    checks=(
        checks.schema(STATED_TICKERS_SCHEMA),
        checks.not_null("cik", "accession", "accepted_at"),
        checks.unique("cik"),
    ),
)

STEPS = (STATED_TICKERS,)
