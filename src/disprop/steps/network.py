"""The extracted company network: Link evidence per report and Links with Validity periods (5.6).

Every annual report read for Links counts: a report whose partition of resolved Link records is
empty still shows that its filer did not re-confirm a Link, so the reports come from the partitions
that exist, not from the records.

The `links` table's periods use everything known now: a delisting ends a firm's Links at its last
trade. That it was one is known only later, once its filings are in and the shares have stopped
trading, so periods cut from the table at a moment would use what came after it. The pairs of an
Event therefore take the periods with each delisting from when it was known (`open_periods`), and a
view as of a moment, as the app's, computes them from what was known then (`links_known_at`).
"""

from datetime import datetime

import polars as pl

from disprop import checks
from disprop.network import LINK_EVIDENCE_SCHEMA, LINKS_SCHEMA, link_evidence, validity_periods
from disprop.pairs import while_listed
from disprop.pipeline import Context, Step
from disprop.tables import Tables


def _link_evidence(context: Context, _: str) -> pl.DataFrame:
    if not context.tables.partitions("resolved_link_records"):
        return pl.DataFrame(schema=LINK_EVIDENCE_SCHEMA)
    return link_evidence(context.tables.read("resolved_link_records"))


def _links(context: Context, _: str) -> pl.DataFrame:
    read = set(context.tables.partitions("resolved_link_records"))
    reports = (
        context.tables.read("annual_reports")
        .filter(pl.col("accession").is_in(sorted(read)))
        .select("cik", "accepted_at")
        .unique()
    )
    gone = context.tables.read("delistings").filter(pl.col("delisted_to").is_null())
    return validity_periods(
        context.tables.read("link_evidence"), reports, gone.select("cik", "ended_at")
    )


def renewal_periods(tables: Tables) -> tuple[pl.DataFrame, pl.DataFrame] | None:
    """The Link evidence and the Links' periods from renewals alone, or None before any report
    was read for Links."""
    read = set(tables.partitions("resolved_link_records"))
    if not read or not tables.partitions("link_evidence"):
        return None
    evidence = tables.read("link_evidence")
    reports = (
        tables.read("annual_reports")
        .filter(pl.col("accession").is_in(sorted(read)))
        .select("cik", "accepted_at")
        .unique()
    )
    no_ends = pl.DataFrame(schema={"cik": pl.Int64(), "ended_at": LINKS_SCHEMA["valid_to"]})
    return evidence, validity_periods(evidence, reports, no_ends)


def open_periods(tables: Tables) -> tuple[pl.DataFrame, pl.DataFrame] | None:
    """The Link evidence and the periods in which each Link was open as known at the time, or None
    before any report was read for Links: its renewals, except while either firm was known to be
    delisted."""
    links = renewal_periods(tables)
    if links is None:
        return None
    evidence, periods = links
    return evidence, while_listed(periods, tables.read("delistings"))


def links_known_at(
    evidence: pl.DataFrame, reports: pl.DataFrame, delistings: pl.DataFrame, moment: datetime
) -> pl.DataFrame:
    """The Validity periods open at a moment, computed from what was known then.

    `evidence` holds Link evidence, `reports` the annual reports read for Links (`cik`,
    `accepted_at`) and `delistings` the firms' delistings (`cik`, `ended_at`, `delisted_from`,
    `delisted_to`).
    """
    gone = delistings.filter(
        pl.col("delisted_from") <= moment,
        pl.col("delisted_to").is_null() | (pl.col("delisted_to") > moment),
    )
    periods = validity_periods(
        evidence.filter(pl.col("accepted_at") <= moment),
        reports.filter(pl.col("accepted_at") <= moment),
        gone.select("cik", "ended_at"),
    )
    return periods.filter(pl.col("valid_to") > moment)


LINK_EVIDENCE = Step(
    name="link_evidence",
    version="1",
    compute=_link_evidence,
    partitions=lambda _: ["all"],
    inputs=("resolved_link_records",),
    checks=(
        checks.schema(LINK_EVIDENCE_SCHEMA),
        checks.not_null("link_id", "link_type", "discloser", "accession", "accepted_at"),
        checks.unique("link_id", "accession"),
    ),
)

LINKS = Step(
    name="links",
    version="2",
    compute=_links,
    partitions=lambda _: ["all"],
    inputs=("link_evidence", "resolved_link_records", "annual_reports", "delistings"),
    checks=(
        checks.schema(LINKS_SCHEMA),
        checks.not_null("link_id", "link_type", "period", "valid_from", "valid_to", "end"),
        checks.unique("link_id", "period"),
    ),
)

STEPS = (LINK_EVIDENCE, LINKS)
