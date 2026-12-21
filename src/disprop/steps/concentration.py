"""Customer concentration facts from filers' XBRL notes (spec 3.1, 9.2).

A filer that depends on a few customers tags each one's share of revenue or receivables as a
concentration fact with the customer as a member of the major-customers axis, by name ("Walmart",
"CardinalHealthInc") or anonymously ("CustomerA"). SEC's Financial Statement Data Sets hold only
the face statements, where such facts are rare, so they come from its Financial Statement and Notes
Data Sets, one archive per quarter, and per month for the latest year: their `dim.tsv` gives each
set of axis members, which `num.tsv` references by hash. The named customers check Supply links
from outside the language model, and the anonymous ones Unnamed dependencies.
"""

import io
import re
import zipfile
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.sources import edgar

NOTES_URL = (
    "https://www.sec.gov/files/dera/data/financial-statement-notes-data-sets/{name}_notes.zip"
)
# SEC publishes a month's data early in the next one, and merges a quarter's months into one
# archive once none of them is among the latest twelve.
PUBLICATION_LAG = timedelta(days=15)
MONTHLY_MONTHS = 12
CUSTOMER_AXIS = "MajorCustomers"
EASTERN = "America/New_York"

CONCENTRATION_SCHEMA: dict[str, pl.DataType] = {
    "accession": pl.String(),
    "cik": pl.Int64(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "period_end": pl.Date(),
    # 0 for a point in time, else the quarters the share covers.
    "quarters": pl.Int32(),
    # The member as tagged, such as "CardinalHealthInc" or "CustomerA".
    "member": pl.String(),
    # What the share is of, such as SalesRevenueNet or AccountsReceivable, and the risk's type.
    "benchmark": pl.String(),
    "risk_type": pl.String(),
    "share": pl.Float64(),
}


def _month_end(index: int) -> date:
    """The last day of a month numbered as year * 12 + month - 1."""
    year, month = divmod(index + 1, 12)
    return date(year, month + 1, 1) - timedelta(days=1)


def notes_periods(today: date) -> list[str]:
    """The data sets published by `today`: a quarter's archive for each quarter before the latest
    twelve months, and each month's from the first quarter holding one of them, as SEC keeps
    October and November 2025 monthly while December 2025 is among the latest."""
    first = edgar.FIRST_FILING_DATE.year * 12
    latest = first - 1
    while _month_end(latest + 1) + PUBLICATION_LAG <= today:
        latest += 1
    earliest_recent = latest - MONTHLY_MONTHS + 1
    monthly_from = earliest_recent - earliest_recent % 3
    periods: list[str] = []
    for index in range(first, latest + 1):
        year, month = divmod(index, 12)
        if index >= monthly_from:
            periods.append(f"{year}_{month + 1:02d}")
        elif month % 3 == 2:
            periods.append(f"{year}q{(month + 1) // 3}")
    return periods


def member_name(member: str) -> str:
    """A member's words: "CardinalHealthInc" becomes "Cardinal Health Inc"."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", member).strip()


def _rows(lines: Iterator[bytes]) -> Iterator[dict[str, str]]:
    header = next(lines).decode().rstrip("\n").split("\t")
    for line in lines:
        yield dict(
            zip(header, line.decode("utf-8", "replace").rstrip("\n").split("\t"), strict=False)
        )


def _segments(text: str) -> dict[str, str]:
    """Each axis of a set of members with its member: "Axis=Member;" pairs."""
    return dict(part.split("=", 1) for part in text.split(";") if "=" in part)


def parse_notes(archive: bytes) -> pl.DataFrame:
    """The concentration facts with a customer member in one Notes Data Set archive."""
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        with bundle.open("dim.tsv") as dimensions:
            members = (
                (row["dimhash"], _segments(row.get("segments", "")))
                for row in _rows(iter(dimensions))
            )
            customers = {key: axes for key, axes in members if CUSTOMER_AXIS in axes}
        facts = []
        with bundle.open("num.tsv") as numbers:
            lines = iter(numbers)
            header = next(lines).decode().rstrip("\n").split("\t")
            for line in lines:
                if b"ConcentrationRiskPercentage" not in line:
                    continue
                row = dict(
                    zip(
                        header,
                        line.decode("utf-8", "replace").rstrip("\n").split("\t"),
                        strict=False,
                    )
                )
                segments = customers.get(row["dimh"])
                if segments is None or not row["tag"].startswith("ConcentrationRiskPercentage"):
                    continue
                facts.append(
                    {
                        "accession": row["adsh"],
                        "period_end": row["ddate"],
                        "quarters": row["qtrs"],
                        "member": segments[CUSTOMER_AXIS],
                        "benchmark": segments.get("ConcentrationRiskByBenchmark"),
                        "risk_type": segments.get("ConcentrationRiskByType"),
                        "share": row["value"],
                    }
                )
        submissions = pl.read_csv(
            bundle.read("sub.tsv"),
            separator="\t",
            quote_char=None,
            infer_schema=False,
            encoding="utf8-lossy",
            columns=["adsh", "cik", "form", "accepted"],
        )
    if not facts:
        return pl.DataFrame(schema=CONCENTRATION_SCHEMA)
    filed = submissions.select(
        pl.col("adsh").alias("accession"),
        pl.col("cik").cast(pl.Int64),
        "form",
        pl.col("accepted")
        .str.slice(0, 19)
        .str.to_datetime("%Y-%m-%d %H:%M:%S")
        .dt.replace_time_zone(EASTERN)
        .dt.convert_time_zone("UTC")
        .dt.cast_time_unit("us")
        .alias("accepted_at"),
    )
    return (
        pl.DataFrame(facts)
        .with_columns(
            pl.col("period_end").str.to_date("%Y%m%d", strict=False),
            pl.col("quarters").cast(pl.Int32, strict=False),
            pl.col("share").cast(pl.Float64, strict=False),
        )
        .join(filed, on="accession", how="inner")
        # A fact tagged nil carries no share.
        .filter(pl.col("share").is_not_null())
        .select(CONCENTRATION_SCHEMA.keys())
        .cast(pl.Schema(CONCENTRATION_SCHEMA))
        .unique()
        .sort("accepted_at", "accession", "member", "period_end", "benchmark")
    )


def _concentration_facts(context: Context, partition: str) -> pl.DataFrame:
    key = f"notes/{partition}.zip"
    # A published period's archive does not change, so one already kept is read again.
    stored = context.raw.latest("sec", key)
    if stored is None:
        url = NOTES_URL.format(name=partition)
        staging = context.raw.staging_path(f"notes-{partition}.zip")
        sha256, size = context.http.download(url, staging)
        stored = context.raw.put_file(
            source="sec", key=key, url=url, file=staging, sha256=sha256, size=size
        )
    return parse_notes(context.raw.read_bytes(stored.sha256))


CONCENTRATION_FACTS = Step(
    name="concentration_facts",
    version="1",
    compute=_concentration_facts,
    partitions=lambda _: notes_periods(datetime.now(UTC).date()),
    volatile=True,
    checks=(
        checks.schema(CONCENTRATION_SCHEMA),
        checks.not_null("accession", "cik", "accepted_at", "member", "share"),
    ),
)

STEPS = (CONCENTRATION_FACTS,)
