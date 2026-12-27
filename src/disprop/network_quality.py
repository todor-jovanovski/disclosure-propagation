"""What the extracted network captures (RQ1, spec 9.2), measured without any label or return.

- External agreement: of the customers that filers name in their XBRL concentration facts, how many
  the same report's extraction found as Supply links, and how close the two revenue shares are; and
  how much likelier Competitors are to be product-similarity peers than any two firms.
- Unique coverage: the share of Links between Listed firms that no baseline network holds at each
  year's end, and how many each one holds.
"""

import re
from collections.abc import Callable, Iterable
from datetime import datetime

import polars as pl

CONCENTRATION_PAIRS_SCHEMA: dict[str, pl.DataType] = {
    # The filer, which supplies, and the customer its fact names.
    "cik": pl.Int64(),
    "customer_cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "member": pl.String(),
    # Its share of the year's revenue in percent, null where only another share is tagged.
    "revenue_share": pl.Float64(),
}
NETWORK_QUALITY_SCHEMA: dict[str, pl.DataType] = {
    # tagged_customers, revenue_share, similarity or coverage.
    "measure": pl.String(),
    "link_type": pl.String(),
    # The year, or null over all.
    "year": pl.Int32(),
    # What the value is a share of, or which baseline holds the Links.
    "part": pl.String(),
    "value": pl.Float64(),
    "count": pl.UInt32(),
}
_REVENUE = r"(?i)sales|revenue"
_WORD = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")
# Members that count customers rather than name one.
_ANONYMOUS = frozenset(
    {
        "customer", "customers", "client", "clients", "distributor", "distributors", "payor",
        "payer", "partner", "partners", "licensee", "tenant", "major", "largest", "top", "one",
        "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
        "first", "second", "third", "fourth", "fifth", "other", "others", "single", "significant",
        "individual", "all", "and", "or", "no", "the", "of", "party", "member", "group",
        "wholesaler", "wholesalers", "retailer", "retailers", "reseller", "vendor", "supplier",
        "government", "commercial", "international", "domestic", "concentration", "sales",
        "revenue", "product", "products", "service", "services", "direct", "external",
    }
)  # fmt: skip


def member_name(member: str) -> str | None:
    """A tagged member's words ("CardinalHealthInc" is Cardinal Health Inc), or None for one that
    names nobody ("CustomerA", "TwoCustomers")."""
    words = _WORD.findall(member.removesuffix("Member"))
    named = [word for word in words if len(word) > 1 and word.lower() not in _ANONYMOUS]
    return " ".join(words) if any(not word.isdigit() for word in named) else None


def concentration_pairs(
    facts: pl.DataFrame, resolve: Callable[[str, datetime], int | None]
) -> pl.DataFrame:
    """The Supplier and Customer pairs filers name in concentration facts.

    `resolve` finds the one company a name means at a moment, or None.
    """
    share = (
        pl.col("share").filter(
            pl.col("benchmark").str.contains(_REVENUE),
            pl.col("quarters") == 4,
            pl.col("share").is_between(0, 1),
            pl.col("period_end") == pl.col("period_end").max(),
        )
        * 100
    )
    mentions = facts.group_by("cik", "accession", "form", "accepted_at", "member").agg(
        share.max().alias("revenue_share")
    )
    found = []
    for cik, member, moment in mentions.select("cik", "member", "accepted_at").iter_rows():
        name = member_name(member)
        customer = None if name is None else resolve(name, moment)
        found.append(None if customer == cik else customer)
    return (
        mentions.with_columns(pl.Series("customer_cik", found, dtype=pl.Int64))
        .filter(pl.col("customer_cik").is_not_null())
        .select(CONCENTRATION_PAIRS_SCHEMA.keys())
        .cast(pl.Schema(CONCENTRATION_PAIRS_SCHEMA))
        .sort("accepted_at", "accession", "member")
    )


def _row(measure: str, link_type: str, part: str, value: float | None, count: int, year=None):
    return {
        "measure": measure,
        "link_type": link_type,
        "year": year,
        "part": part,
        "value": value,
        "count": count,
    }


def tagged_customers(
    tagged: pl.DataFrame, evidence: pl.DataFrame, read: Iterable[str]
) -> list[dict]:
    """How many tagged customers the same report's Supply evidence names, by year and in all, and
    how far its revenue shares lie from the tagged ones.

    `read` holds the reports read for Links; others say nothing about the extraction.
    """
    pairs = tagged.filter(pl.col("accession").is_in(list(read))).unique(
        ["accession", "customer_cik"]
    )
    stated = (
        evidence.filter(pl.col("link_type") == "supply", pl.col("discloser") == pl.col("a_cik"))
        .select(
            "accession",
            pl.col("b_cik").alias("customer_cik"),
            pl.col("revenue_share").alias("extracted_share"),
            pl.lit(True).alias("found"),
        )
        .unique(["accession", "customer_cik"])
    )
    matched = pairs.join(stated, on=["accession", "customer_cik"], how="left").with_columns(
        pl.col("found").fill_null(False), pl.col("accepted_at").dt.year().alias("year")
    )
    if matched.is_empty():
        return []
    rows = [
        _row("tagged_customers", "supply", "found", float(matched["found"].mean()), matched.height)  # type: ignore[arg-type]
    ]
    for (year,), group in matched.sort("year").group_by("year", maintain_order=True):
        value = float(group["found"].mean())  # type: ignore[arg-type]
        rows.append(_row("tagged_customers", "supply", "found", value, group.height, year))
    shares = matched.filter(
        pl.col("revenue_share").is_not_null(), pl.col("extracted_share").is_not_null()
    )
    if shares.height:
        gap = (shares["revenue_share"] - shares["extracted_share"]).abs()
        within = float((gap <= 1).mean())  # type: ignore[arg-type]
        rows.append(_row("revenue_share", "supply", "within 1 point", within, shares.height))
    return rows


BASELINES = ("same_sic3", "correlation_partner", "product_peer")


def coverage(links: pl.DataFrame, peer_share: float | None) -> list[dict]:
    """How many Links each baseline network holds, and how many none does.

    `links` holds each Link open at a year's end (`year`, `link_type`) with whether each baseline
    connects its firms then; `peer_share` is the share of all firm pairs that are peers.
    """
    absent = ~pl.any_horizontal(pl.col(BASELINES).fill_null(False))
    rows = []
    for (link_type, year), group in links.sort("link_type", "year").group_by(
        "link_type", "year", maintain_order=True
    ):
        for part, held in (
            *((name, pl.col(name).fill_null(False)) for name in BASELINES),
            ("none", absent),
        ):
            value = float(group.select(held.mean()).item())
            rows.append(_row("coverage", str(link_type), part, value, group.height, year))
    rivals = links.filter(
        pl.col("link_type") == "competition", pl.col("product_peer").is_not_null()
    )
    if rivals.height and peer_share:
        held = float(rivals.select(pl.col("product_peer").mean()).item())
        rows.append(_row("similarity", "competition", "peers", held, rivals.height))
        rows.append(_row("similarity", "competition", "lift", held / peer_share, rivals.height))
    return rows
