"""Industry codes over time: each filer's SIC code as of each of its XBRL filings.

SEC's Financial Statement Data Sets record, for every XBRL filing, the SIC code the Commission had
assigned to the filer as of the filing date. That is a point-in-time industry history in one
download per quarter, against one request per filing for EDGAR's filing headers. Filings without
XBRL, such as foreign issuers' annual reports before IFRS tagging, are missing; the current code
from the submissions snapshot closes the history. SEC's description of each code comes from its
company data, kept apart so that readers of it do not depend on the companies' daily changes.
"""

import io
import zipfile
from datetime import UTC, date, datetime, time, timedelta

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.sources import edgar

FSDS_URL = "https://www.sec.gov/files/dera/data/financial-statement-data-sets/{quarter}.zip"
# SEC publishes a quarter's data set a few weeks after the quarter ends.
PUBLICATION_LAG = timedelta(days=30)
EASTERN = "America/New_York"

FSDS_SUBMISSIONS_SCHEMA: dict[str, pl.DataType] = {
    "accession": pl.String(),
    "cik": pl.Int64(),
    "sic": pl.String(),
    "country_business": pl.String(),
    "country_incorporation": pl.String(),
    "filer_status": pl.String(),
    "form": pl.String(),
    "period": pl.Date(),
    "fiscal_year": pl.Int32(),
    "fiscal_period": pl.String(),
    "filed": pl.Date(),
    "accepted_at": pl.Datetime("us", "UTC"),
}

# One row per change of a filer's SIC code; `known_at` is the Knowledge time of the change.
SIC_HISTORY_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "known_at": pl.Datetime("us", "UTC"),
    "sic": pl.String(),
    "source": pl.String(),
}

# SEC's industry title of each SIC code in use, such as "Semiconductors & Related Devices".
SIC_DESCRIPTIONS_SCHEMA: dict[str, pl.DataType] = {
    "sic": pl.String(),
    "description": pl.String(),
}


def published_quarters(today: date) -> list[str]:
    quarters = []
    year, quarter = edgar.FIRST_FILING_DATE.year, 1
    while True:
        end = date(year + quarter // 4, quarter % 4 * 3 + 1, 1) - timedelta(days=1)
        if end + PUBLICATION_LAG > today:
            return quarters
        quarters.append(f"{year}q{quarter}")
        year, quarter = (year + 1, 1) if quarter == 4 else (year, quarter + 1)


def parse_submissions(archive: bytes) -> pl.DataFrame:
    """The submissions table (sub.txt) of one quarter's data set."""
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        text = bundle.read("sub.txt")
    raw = pl.read_csv(
        text, separator="\t", quote_char=None, infer_schema=False, encoding="utf8-lossy"
    )
    return raw.select(
        pl.col("adsh").alias("accession"),
        pl.col("cik").cast(pl.Int64),
        pl.col("sic").str.zfill(4).alias("sic"),
        pl.col("countryba").alias("country_business"),
        pl.col("countryinc").alias("country_incorporation"),
        pl.col("afs").alias("filer_status"),
        "form",
        pl.col("period").str.to_date("%Y%m%d", strict=False).alias("period"),
        pl.col("fy").cast(pl.Int32, strict=False).alias("fiscal_year"),
        pl.col("fp").alias("fiscal_period"),
        pl.col("filed").str.to_date("%Y%m%d").alias("filed"),
        # Acceptance times are EDGAR's, in US Eastern time.
        pl.col("accepted")
        .str.slice(0, 19)
        .str.to_datetime("%Y-%m-%d %H:%M:%S")
        .dt.replace_time_zone(EASTERN)
        .dt.convert_time_zone("UTC")
        .dt.cast_time_unit("us")
        .alias("accepted_at"),
    ).cast(pl.Schema(FSDS_SUBMISSIONS_SCHEMA))


def _fsds_submissions(context: Context, partition: str) -> pl.DataFrame:
    url = FSDS_URL.format(quarter=partition)
    staging = context.raw.staging_path(f"fsds-{partition}.zip")
    sha256, size = context.http.download(url, staging)
    stored = context.raw.put_file(
        source="sec", key=f"fsds/{partition}.zip", url=url, file=staging, sha256=sha256, size=size
    )
    return parse_submissions(context.raw.read_bytes(stored.sha256)).sort("accepted_at")


def sic_history(
    submissions: pl.DataFrame, filings: pl.DataFrame, companies: pl.DataFrame, snapshot: datetime
) -> pl.DataFrame:
    """Each filer's SIC changes, timed by acceptance; the current code closes the history."""
    observed = (
        submissions.filter(pl.col("sic").is_not_null() & (pl.col("sic") != "0000"))
        .join(
            filings.select("accession", pl.col("accepted_at").alias("edgar_accepted_at")),
            on="accession",
            how="left",
        )
        .select(
            "cik",
            pl.coalesce("edgar_accepted_at", "accepted_at").alias("known_at"),
            "sic",
            pl.lit("fsds").alias("source"),
        )
    )
    current = companies.filter(pl.col("sic").is_not_null() & (pl.col("sic") != "")).select(
        "cik",
        pl.lit(snapshot, pl.Datetime("us", "UTC")).alias("known_at"),
        pl.col("sic").str.zfill(4).alias("sic"),
        pl.lit("current").alias("source"),
    )
    return (
        pl.concat([observed, current])
        .sort("cik", "known_at")
        .filter(pl.col("sic") != pl.col("sic").shift(1).over("cik").fill_null(""))
        .select(SIC_HISTORY_SCHEMA.keys())
        .cast(pl.Schema(SIC_HISTORY_SCHEMA))
    )


def _sic_history(context: Context, _: str) -> pl.DataFrame:
    snapshot_date = context.tables.read("sec_submissions").get_column("snapshot").max()
    if not isinstance(snapshot_date, date):
        raise RuntimeError("no submissions snapshot yet: run the sec_submissions step first")
    return sic_history(
        context.tables.read("fsds_submissions"),
        context.tables.read("filings").select("accession", "accepted_at"),
        context.tables.read("companies").select("cik", "sic"),
        datetime.combine(snapshot_date, time(), tzinfo=UTC),
    )


def sic_descriptions(companies: pl.DataFrame) -> pl.DataFrame:
    """Each SIC code's description, the most common one among the companies that have the code."""
    return (
        companies.filter(pl.col("sic").is_not_null(), pl.col("sic_description").is_not_null())
        .group_by(pl.col("sic").str.zfill(4), pl.col("sic_description").alias("description"))
        .len()
        .sort("sic", "len", "description", descending=[False, True, False])
        .unique("sic", keep="first", maintain_order=True)
        .select(SIC_DESCRIPTIONS_SCHEMA.keys())
    )


def _sic_descriptions(context: Context, _: str) -> pl.DataFrame:
    return sic_descriptions(context.tables.read("companies"))


FSDS_SUBMISSIONS = Step(
    name="fsds_submissions",
    version="1",
    compute=_fsds_submissions,
    partitions=lambda _: published_quarters(datetime.now(UTC).date()),
    volatile=True,
    checks=(
        checks.schema(FSDS_SUBMISSIONS_SCHEMA),
        checks.not_null("accession", "cik", "form", "filed", "accepted_at"),
        checks.unique("accession"),
    ),
)

SIC_HISTORY = Step(
    name="sic_history",
    version="1",
    compute=_sic_history,
    partitions=lambda _: ["all"],
    inputs=("fsds_submissions", "filings", "companies", "sec_submissions"),
    checks=(
        checks.schema(SIC_HISTORY_SCHEMA),
        checks.not_null("cik", "known_at", "sic", "source"),
    ),
)

SIC_DESCRIPTIONS = Step(
    name="sic_descriptions",
    version="1",
    compute=_sic_descriptions,
    partitions=lambda _: ["all"],
    inputs=("companies",),
    checks=(
        checks.schema(SIC_DESCRIPTIONS_SCHEMA),
        checks.not_null("sic", "description"),
        checks.unique("sic"),
    ),
)

STEPS = (FSDS_SUBMISSIONS, SIC_HISTORY, SIC_DESCRIPTIONS)
