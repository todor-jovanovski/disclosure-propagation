"""Steps that turn SEC EDGAR's bulk submissions file into the filings and companies tables."""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.sources import edgar
from disprop.tables import rows_to_frame

SUBMISSIONS_SCHEMA: dict[str, pl.DataType] = {
    "snapshot": pl.Date(),
    "sha256": pl.String(),
    "size": pl.Int64(),
    "fetched_at": pl.Datetime("us", "UTC"),
}

# One row per filing of the forms in `edgar.FORMS` since 2015; `accepted_at` is its Knowledge time.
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

# The state of every filer in `filings` as of the snapshot; former names carry their dates.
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
}


def _today(_: Context) -> list[str]:
    return [datetime.now(UTC).date().isoformat()]


def _single(_: Context) -> list[str]:
    return ["all"]


def _download_submissions(context: Context, partition: str) -> pl.DataFrame:
    staging = context.raw.staging_path(f"submissions-{partition}.zip")
    sha256, size = context.http.download(edgar.BULK_SUBMISSIONS_URL, staging)
    stored = context.raw.put_file(
        source="sec",
        key="bulkdata/submissions.zip",
        url=edgar.BULK_SUBMISSIONS_URL,
        file=staging,
        sha256=sha256,
        size=size,
    )
    row = {
        "snapshot": date.fromisoformat(partition),
        "sha256": stored.sha256,
        "size": stored.size,
        "fetched_at": stored.fetched_at,
    }
    return pl.DataFrame([row], schema=SUBMISSIONS_SCHEMA)


def _latest_snapshot(context: Context, _: str) -> Mapping[str, Sequence[str] | None]:
    snapshots = context.tables.partitions("sec_submissions")
    if not snapshots:
        raise RuntimeError("no submissions snapshot yet: run the sec_submissions step first")
    return {"sec_submissions": [snapshots[-1]]}


def _snapshot_archive(context: Context) -> Path:
    latest = _latest_snapshot(context, "")["sec_submissions"]
    row = context.tables.read("sec_submissions", latest).row(0, named=True)
    return context.raw.path(row["sha256"])


def _filings(context: Context, _: str) -> pl.DataFrame:
    rows = (
        row
        for cik, is_main, document in edgar.iter_submission_documents(_snapshot_archive(context))
        for row in edgar.filing_rows(cik, edgar.filing_columns(document, is_main))
    )
    return rows_to_frame(rows, FILINGS_SCHEMA).sort("accepted_at", "cik", "accession")


def _companies(context: Context, _: str) -> pl.DataFrame:
    filers = set(context.tables.read("filings").get_column("cik").unique().to_list())
    documents = edgar.iter_submission_documents(
        _snapshot_archive(context), main_only=True, ciks=filers
    )
    rows = (edgar.company_row(cik, document) for cik, _, document in documents)
    return rows_to_frame(rows, COMPANIES_SCHEMA).sort("cik")


SEC_SUBMISSIONS = Step(
    name="sec_submissions",
    version="1",
    compute=_download_submissions,
    partitions=_today,
    volatile=True,
    checks=(checks.schema(SUBMISSIONS_SCHEMA),),
)

FILINGS = Step(
    name="filings",
    version="1",
    compute=_filings,
    partitions=_single,
    inputs=("sec_submissions",),
    reads=_latest_snapshot,
    checks=(
        checks.schema(FILINGS_SCHEMA),
        checks.not_null("cik", "accession", "form", "filed", "accepted_at"),
        checks.unique("cik", "accession"),
    ),
)

COMPANIES = Step(
    name="companies",
    version="1",
    compute=_companies,
    partitions=_single,
    inputs=("sec_submissions", "filings"),
    reads=_latest_snapshot,
    checks=(
        checks.schema(COMPANIES_SCHEMA),
        checks.not_null("cik", "name"),
        checks.unique("cik"),
    ),
)

STEPS = (SEC_SUBMISSIONS, FILINGS, COMPANIES)
