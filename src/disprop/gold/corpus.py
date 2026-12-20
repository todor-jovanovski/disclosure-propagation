"""The gold corpus: the filings that document steps cover when `DISPROP_CORPUS` is `gold`.

Before the items are drawn it holds every unit, so that the reports' passages and the pools' and
reserve's screens exist to draw them from; afterwards it holds each component's items, so model
runs read only what is labeled. Each Shock card item brings its Source's latest annual report
before it, whose brand names Masking uses.
"""

import polars as pl

from disprop.sources import edgar

UNIT = "unit"
ITEM = "item"
REPORT_COMPONENTS = ("annual_reports",)
DISCLOSURE_COMPONENTS = ("six_k", "officer_change", "shock_cards")

SAMPLE_SCHEMA: dict[str, pl.DataType] = {
    "component": pl.String(),
    # "unit" for a drawn unit, "item" for a labeled item within one.
    "phase": pl.String(),
    "item": pl.String(),
    "accession": pl.String(),
    "cik": pl.Int64(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "split": pl.String(),
    "blind": pl.Boolean(),
}


def sample_rows(units: pl.DataFrame, items: pl.DataFrame) -> pl.DataFrame:
    """The drawn units and items as one table."""
    accepted = units.select("accession", "accepted_at").unique("accession")
    return pl.concat(
        [
            units.select(
                "component",
                pl.lit(UNIT).alias("phase"),
                pl.col("accession").alias("item"),
                "accession",
                "cik",
                "accepted_at",
                "split",
                pl.lit(False).alias("blind"),
            ),
            items.join(accepted, on="accession", how="left").select(
                "component",
                pl.lit(ITEM).alias("phase"),
                "item",
                "accession",
                "cik",
                "accepted_at",
                "split",
                "blind",
            ),
        ]
    ).cast(pl.Schema(SAMPLE_SCHEMA))


def _members(sample: pl.DataFrame, components: tuple[str, ...]) -> pl.DataFrame:
    """Each component's items once it has some, else its units."""
    chosen = sample.filter(pl.col("component").is_in(components))
    itemized = set(chosen.filter(pl.col("phase") == ITEM).get_column("component").to_list())
    return chosen.filter(
        pl.when(pl.col("component").is_in(sorted(itemized)))
        .then(pl.col("phase") == ITEM)
        .otherwise(pl.col("phase") == UNIT)
    )


def disclosure_filers(sample: pl.DataFrame) -> pl.DataFrame:
    """The sampled disclosures, each with the filer it was drawn for (`cik`, `accession`)."""
    return _members(sample, DISCLOSURE_COMPONENTS).select("cik", "accession").unique()


def report_filers(sample: pl.DataFrame, filings: pl.DataFrame) -> pl.DataFrame:
    """The sampled reports, and each Shock card item's Source's latest report before it, each
    with its filer (`cik`, `accession`)."""
    reports = _members(sample, REPORT_COMPONENTS).select("cik", "accession")
    cards = sample.filter(pl.col("component") == "shock_cards", pl.col("phase") == ITEM)
    if cards.is_empty():
        return reports.unique()
    annual = filings.filter(pl.col("form").is_in(edgar.ANNUAL_REPORT_FORMS)).select(
        "cik", "accession", pl.col("accepted_at").alias("report_accepted_at")
    )
    latest = (
        cards.select("cik", "item", "accepted_at")
        .join(annual, on="cik")
        .filter(pl.col("report_accepted_at") < pl.col("accepted_at"))
        .sort("report_accepted_at")
        .group_by("item")
        .last()
    )
    return pl.concat([reports, latest.select("cik", "accession")]).unique()
