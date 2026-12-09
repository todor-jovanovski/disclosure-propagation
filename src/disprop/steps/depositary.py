"""Depositary ratios from the registrations of depositary share programs (Form F-6).

A foreign issuer's US listing is often an American depositary share standing for several ordinary
shares, while its cover page may title the listed security "Common Shares" (TSMC). Every program
is registered on Form F-6, and a ratio change is registered by amendment, so the issuer's F-6
filings show both that its listing is a depositary share and its ratio over time. A 20-F filer
without any F-6 lists its ordinary shares directly (ASML, Check Point).
"""

import logging
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import polars as pl

from disprop import checks
from disprop.depositary import depositary_ratio
from disprop.documents import decode, document_blocks
from disprop.http import HttpError
from disprop.pipeline import Context, Step, latest
from disprop.sources import edgar
from disprop.steps.annual_reports import TEXT_EXTENSIONS
from disprop.steps.sec import snapshot_archive

log = logging.getLogger(__name__)

DEPOSITARY_FILINGS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "primary_document": pl.String(),
}

DEPOSITARY_RATIOS_SCHEMA: dict[str, pl.DataType] = {
    **DEPOSITARY_FILINGS_SCHEMA,
    # Ordinary shares per depositary share; null when the filing states none that can be read.
    "ratio": pl.Float64(),
    "document": pl.String(),
    # "read", "not_stated", or "unavailable" when a document could not be fetched; rerunning the
    # step with --force retries the unavailable ones, whose documents are fetched once.
    "status": pl.String(),
}

FETCH_WORKERS = 4
# EDGAR answers some archived exhibits with 504 for minutes; a short retry budget defers them.
FETCH_RETRIES = 2


def _depositary_filings(context: Context, _: str) -> pl.DataFrame:
    filers = set(context.tables.read("filings").get_column("cik").unique().to_list())
    rows = (
        row
        for cik, is_main, document in edgar.iter_submission_documents(
            snapshot_archive(context, "sec_submissions"), ciks=filers
        )
        for row in edgar.depositary_rows(cik, edgar.filing_columns(document, is_main))
    )
    return (
        pl.DataFrame(list(rows), schema=DEPOSITARY_FILINGS_SCHEMA)
        .unique("accession", keep="first")
        .sort("cik", "accepted_at")
    )


def filing_ratio(context: Context, filing: dict[str, Any]) -> dict[str, Any]:
    """The ratio a depositary filing states, read from its main document, else its exhibits."""
    cik, accession = filing["cik"], filing["accession"]
    names = [filing["primary_document"]] if filing["primary_document"] else []
    unavailable = False
    try:
        index = context.fetch(
            source="sec",
            key=f"{accession}/{accession}-index.htm",
            url=edgar.filing_index_url(cik, accession),
            retries=FETCH_RETRIES,
        )
    except HttpError as error:
        log.warning("depositary filing index unavailable: %s", error)
        index, unavailable = None, True
    if index is not None:
        names += [
            listed["document"]
            for listed in edgar.parse_filing_index(decode(index))
            if listed["document"] not in names
            and listed["document"].lower().endswith(TEXT_EXTENSIONS)
            and listed["document"] != f"{accession}.txt"
        ]
    for name in names:
        try:
            content = context.fetch(
                source="sec",
                key=f"{accession}/{name}",
                url=edgar.filing_folder_url(cik, accession) + name,
                retries=FETCH_RETRIES,
            )
        except HttpError as error:
            log.warning("depositary document unavailable: %s", error)
            unavailable = True
            continue
        if content is None:
            continue
        ratio = depositary_ratio([block.text for block in document_blocks(content, name)])
        if ratio is not None:
            return {**filing, "ratio": ratio, "document": name, "status": "read"}
    status = "unavailable" if unavailable else "not_stated"
    return {**filing, "ratio": None, "document": None, "status": status}


def _depositary_ratios(context: Context, _: str) -> pl.DataFrame:
    filings = context.tables.read("depositary_filings")
    context.http  # noqa: B018 - create the shared client before the worker threads use it
    with ThreadPoolExecutor(max_workers=FETCH_WORKERS) as pool:
        rows = list(pool.map(partial(filing_ratio, context), filings.iter_rows(named=True)))
    unavailable = sum(row["status"] == "unavailable" for row in rows)
    if unavailable:
        log.warning("%d depositary filings unavailable; rerun with --force later", unavailable)
    return pl.DataFrame(rows, schema=DEPOSITARY_RATIOS_SCHEMA).sort("cik", "accepted_at")


DEPOSITARY_FILINGS = Step(
    name="depositary_filings",
    version="1",
    compute=_depositary_filings,
    partitions=lambda _: ["all"],
    inputs=("sec_submissions", "filings"),
    reads=latest("sec_submissions"),
    checks=(
        checks.schema(DEPOSITARY_FILINGS_SCHEMA),
        checks.not_null("cik", "accession", "form", "accepted_at"),
        checks.unique("accession"),
    ),
)

DEPOSITARY_RATIOS = Step(
    name="depositary_ratios",
    version="1",
    compute=_depositary_ratios,
    partitions=lambda _: ["all"],
    inputs=("depositary_filings",),
    checks=(
        checks.schema(DEPOSITARY_RATIOS_SCHEMA),
        checks.not_null("cik", "accession", "accepted_at", "status"),
        checks.unique("accession"),
        # Micro-cap programs raise their ratio repeatedly to keep a listing price, up to millions.
        checks.in_range("ratio", 0.0001),
    ),
)

STEPS = (DEPOSITARY_FILINGS, DEPOSITARY_RATIOS)
