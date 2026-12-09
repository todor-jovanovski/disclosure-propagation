"""The extracted company network: Link evidence per report and Links with Validity periods (5.6).

Every annual report read for Links counts: a report whose partition of resolved Link records is
empty still shows that its filer did not re-confirm a Link, so the reports come from the partitions
that exist, not from the records.
"""

import polars as pl

from disprop import checks
from disprop.network import LINK_EVIDENCE_SCHEMA, LINKS_SCHEMA, link_evidence, validity_periods
from disprop.pipeline import Context, Step
from disprop.steps.coverage import delisted_companies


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
    ends = delisted_companies(
        context.tables.read("filings").select("cik", "form", "accepted_at"),
        context.tables.read("sic_history").select("cik", "known_at", "sic"),
    ).select("cik", pl.col("notice").alias("ended_at"))
    return validity_periods(context.tables.read("link_evidence"), reports, ends)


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
    version="1",
    compute=_links,
    partitions=lambda _: ["all"],
    inputs=("link_evidence", "resolved_link_records", "annual_reports", "filings", "sic_history"),
    checks=(
        checks.schema(LINKS_SCHEMA),
        checks.not_null("link_id", "link_type", "period", "valid_from", "valid_to", "end"),
        checks.unique("link_id", "period"),
    ),
)

STEPS = (LINK_EVIDENCE, LINKS)
