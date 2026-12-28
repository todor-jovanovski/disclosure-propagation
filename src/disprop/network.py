"""Links from resolved Link records: evidence per report and Validity periods (spec 5.6).

A Supply link runs from its Supplier (node a) to its Customer (node b); a Competition link joins two
Competitors in a fixed order. A node is a company's CIK or, for an External entity, its normalized
name. Each annual report that states a Link is one piece of evidence, with the strongest attributes
its passages state. A Validity period starts at the Knowledge time of its first evidence and lasts
while the evidence is renewed: it ends when neither firm's next annual report read for Links
re-confirms it, when 15 months pass without renewal, or when either firm delists or merges away.
Evidence after a firm has delisted is ignored, so a Link is never inherited through a merger.
"""

import calendar
import hashlib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

import polars as pl

# Evidence not renewed within this many months expires.
RENEWAL_MONTHS = 15

LINK_EVIDENCE_SCHEMA: dict[str, pl.DataType] = {
    "link_id": pl.String(),
    # supply or competition.
    "link_type": pl.String(),
    "a_cik": pl.Int64(),
    "a_external": pl.String(),
    "b_cik": pl.Int64(),
    "b_external": pl.String(),
    # The filer of the report, one of the two nodes; `accepted_at` is the Knowledge time.
    "discloser": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "records": pl.UInt32(),
    "passages": pl.List(pl.Int32()),
    "quotes": pl.List(pl.String()),
    "flow": pl.String(),
    "revenue_share": pl.Float64(),
    "supplier_dependency": pl.String(),
    "customer_dependency": pl.String(),
    "specificity": pl.String(),
    "prominence": pl.String(),
}

LINKS_SCHEMA: dict[str, pl.DataType] = {
    "link_id": pl.String(),
    "link_type": pl.String(),
    "a_cik": pl.Int64(),
    "a_external": pl.String(),
    "b_cik": pl.Int64(),
    "b_external": pl.String(),
    # Validity periods of one Link are numbered from 1; `valid_to` is exclusive.
    "period": pl.Int32(),
    "valid_from": pl.Datetime("us", "UTC"),
    "valid_to": pl.Datetime("us", "UTC"),
    # not_renewed, expired or delisted.
    "end": pl.String(),
    "reports": pl.UInt32(),
    "disclosed_by_a": pl.Boolean(),
    "disclosed_by_b": pl.Boolean(),
}

# Attribute levels from weakest to strongest; a report's evidence keeps its strongest statement.
LEVELS = {
    "supplier_dependency": [
        "not_applicable",
        "mentioned",
        "significant_customer",
        "largest_customer",
    ],
    "customer_dependency": [
        "not_applicable",
        "mentioned",
        "one_of_several",
        "limited_sources",
        "sole_source",
    ],
    "specificity": ["not_applicable", "unknown", "generic", "specific"],
    "prominence": ["not_applicable", "listed", "principal"],
}
_UNSTATED_FLOWS = ("unknown", "not_applicable")
_NODE_COLUMNS = ("a_cik", "a_external", "b_cik", "b_external")


def _link_id(link_type: str, a_node: str, b_node: str) -> str:
    return hashlib.sha256(f"{link_type}|{a_node}|{b_node}".encode()).hexdigest()[:16]


def oriented(records: pl.DataFrame) -> pl.DataFrame:
    """Each resolved Link record with its Link's type, nodes and identifier.

    `records` holds the filer (`cik`), `role`, `counterparty_cik` and `counterparty_key`: the
    counterparty is the Customer when its role is customer, the Supplier when it is supplier.
    """
    # Zero-padded, so that two companies' nodes sort by CIK.
    filer = pl.format("cik:{}", pl.col("cik").cast(pl.String).str.zfill(10))
    counterparty = (
        pl.when(pl.col("counterparty_cik").is_not_null())
        .then(pl.format("cik:{}", pl.col("counterparty_cik").cast(pl.String).str.zfill(10)))
        .otherwise(pl.format("ext:{}", pl.col("counterparty_key")))
    )
    role = pl.col("role")
    framed = records.with_columns(filer.alias("_filer"), counterparty.alias("_other")).with_columns(
        pl.when(role == "competitor")
        .then(pl.lit("competition"))
        .otherwise(pl.lit("supply"))
        .alias("link_type"),
        pl.when(role == "supplier")
        .then(pl.col("_other"))
        .when(role == "customer")
        .then(pl.col("_filer"))
        .otherwise(pl.min_horizontal("_filer", "_other"))
        .alias("_a"),
        pl.when(role == "supplier")
        .then(pl.col("_filer"))
        .when(role == "customer")
        .then(pl.col("_other"))
        .otherwise(pl.max_horizontal("_filer", "_other"))
        .alias("_b"),
    )
    nodes = []
    for side in ("a", "b"):
        node = pl.col(f"_{side}")
        nodes += [
            pl.when(node.str.starts_with("cik:"))
            .then(node.str.strip_prefix("cik:").cast(pl.Int64))
            .alias(f"{side}_cik"),
            pl.when(node.str.starts_with("ext:"))
            .then(node.str.strip_prefix("ext:"))
            .alias(f"{side}_external"),
        ]
    return framed.with_columns(
        *nodes,
        pl.struct("link_type", "_a", "_b")
        .map_elements(
            lambda link: _link_id(link["link_type"], link["_a"], link["_b"]),
            return_dtype=pl.String,
        )
        .alias("link_id"),
    ).drop("_filer", "_other", "_a", "_b")


def _strongest(column: str) -> pl.Expr:
    levels = LEVELS[column]
    rank = pl.col(column).replace_strict(levels, list(range(len(levels))), default=0)
    return (
        rank.max()
        .replace_strict(list(range(len(levels))), levels, return_dtype=pl.String)
        .alias(column)
    )


def link_evidence(records: pl.DataFrame) -> pl.DataFrame:
    """One row per Link and report stating it, with the strongest attributes the report states."""
    if records.is_empty():
        return pl.DataFrame(schema=LINK_EVIDENCE_SCHEMA)
    flows = pl.col("flow").filter(~pl.col("flow").is_in(_UNSTATED_FLOWS))
    default_flow = (
        pl.when(pl.col("link_type").first() == "supply")
        .then(pl.lit("unknown"))
        .otherwise(pl.lit("not_applicable"))
    )
    return (
        oriented(records)
        .sort("passage")
        .group_by("link_id", "link_type", *_NODE_COLUMNS, "accession")
        .agg(
            pl.col("cik").first().alias("discloser"),
            pl.col("accepted_at").first(),
            pl.len().alias("records"),
            pl.col("passage").unique(maintain_order=True).alias("passages"),
            pl.col("quote").unique(maintain_order=True).alias("quotes"),
            pl.coalesce(flows.first(), default_flow).alias("flow"),
            pl.col("revenue_share").max(),
            *[_strongest(column) for column in LEVELS],
        )
        .select(LINK_EVIDENCE_SCHEMA.keys())
        .cast(pl.Schema(LINK_EVIDENCE_SCHEMA))
        .sort("link_id", "accepted_at")
    )


def stated_attributes() -> list[pl.Expr]:
    """A Link's attributes from each side's latest report, over the rows of those reports: the
    strongest Dependency, Input specificity and Prominence of the two, the larger revenue share,
    and the flow the later one states, else the other."""
    flows = pl.col("flow").sort_by("accepted_at", descending=True)
    stated = flows.filter(~flows.is_in(_UNSTATED_FLOWS))
    return [
        pl.coalesce(stated.first(), flows.first()).alias("flow"),
        pl.col("revenue_share").max(),
        *[_strongest(column) for column in LEVELS],
    ]


def link_attributes(evidence: pl.DataFrame) -> pl.DataFrame:
    """Each Link's attributes, as each side's latest report in its evidence states them."""
    latest = evidence.sort("accepted_at").group_by("link_id", "discloser").last()
    return latest.group_by("link_id").agg(stated_attributes())


def add_months(moment: datetime, months: int) -> datetime:
    index = moment.month - 1 + months
    year, month = moment.year + index // 12, index % 12 + 1
    return moment.replace(
        year=year, month=month, day=min(moment.day, calendar.monthrange(year, month)[1])
    )


@dataclass
class _Period:
    start: datetime
    last: datetime
    reports: int = 1
    disclosers: set[int] = field(default_factory=set)


def renewal_deadline(
    last: datetime, firms: Iterable[int], reports: Mapping[int, list[datetime]]
) -> tuple[datetime, str]:
    """When evidence from `last` lapses unless renewed, and why.

    The firms whose annual reports are read for Links must each file their next one, and the
    evidence lapses at the later of them; while one has not filed yet, it expires after 15 months.
    """
    expiry = add_months(last, RENEWAL_MONTHS)
    following = []
    for firm in firms:
        if firm not in reports:
            continue
        later = [moment for moment in reports[firm] if moment > last]
        if not later:
            return expiry, "expired"
        following.append(min(later))
    if following and max(following) < expiry:
        return max(following), "not_renewed"
    return expiry, "expired"


def validity_periods(
    evidence: pl.DataFrame,
    reports: pl.DataFrame,
    ends: pl.DataFrame,
) -> pl.DataFrame:
    """Each Link's Validity periods.

    `evidence` holds one row per Link and report (`link_id`, `link_type`, the nodes, `discloser`,
    `accepted_at`); `reports` every annual report read for Links (`cik`, `accepted_at`); `ends`
    when a firm delisted or merged away (`cik`, `ended_at`).
    """
    report_times: dict[int, list[datetime]] = {}
    for cik, moment in reports.select("cik", "accepted_at").sort("accepted_at").iter_rows():
        report_times.setdefault(cik, []).append(moment)
    ended: dict[int, datetime] = {}
    for cik, moment in ends.select("cik", "ended_at").iter_rows():
        ended[cik] = min(moment, ended.get(cik, moment))
    rows: list[dict[str, object]] = []
    ordered = evidence.sort("link_id", "accepted_at")
    for (link_id,), group in ordered.group_by("link_id", maintain_order=True):
        link = group.row(0, named=True)
        firms = [cik for cik in (link["a_cik"], link["b_cik"]) if cik is not None]
        firm_end = min((ended[cik] for cik in firms if cik in ended), default=None)
        periods: list[_Period] = []
        for discloser, moment in group.select("discloser", "accepted_at").iter_rows():
            if firm_end is not None and moment >= firm_end:
                break
            current = periods[-1] if periods else None
            if (
                current is not None
                and moment <= renewal_deadline(current.last, firms, report_times)[0]
            ):
                current.last = moment
                current.reports += 1
                current.disclosers.add(discloser)
                continue
            periods.append(_Period(start=moment, last=moment, disclosers={discloser}))
        for number, period in enumerate(periods, 1):
            valid_to, end = renewal_deadline(period.last, firms, report_times)
            if firm_end is not None and firm_end < valid_to:
                valid_to, end = firm_end, "delisted"
            rows.append(
                {
                    "link_id": link_id,
                    **{column: link[column] for column in ("link_type", *_NODE_COLUMNS)},
                    "period": number,
                    "valid_from": period.start,
                    "valid_to": valid_to,
                    "end": end,
                    "reports": period.reports,
                    "disclosed_by_a": link["a_cik"] in period.disclosers,
                    "disclosed_by_b": link["b_cik"] in period.disclosers,
                }
            )
    return pl.DataFrame(rows, schema=LINKS_SCHEMA).sort("link_id", "period")
