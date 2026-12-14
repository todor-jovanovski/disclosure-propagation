"""The gold corpus: the filings that document steps cover when `DISPROP_CORPUS` is `gold`.

Before the items are drawn it holds every unit, so that the reports' passages and the pools' and
reserve's screens exist to draw them from; afterwards it holds each component's items, so model
runs read only what is labeled. Shock card items bring their Source's annual reports of the two
years before them, whose brand names Masking uses.
"""

from datetime import timedelta

import polars as pl

from disprop.sources import edgar

UNIT = "unit"
ITEM = "item"
REPORT_COMPONENTS = ("annual_reports",)
DISCLOSURE_COMPONENTS = ("six_k", "officer_change", "shock_cards")
BRAND_YEARS = timedelta(days=730)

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


def disclosure_accessions(sample: pl.DataFrame) -> set[str]:
    return set(_members(sample, DISCLOSURE_COMPONENTS).get_column("accession").to_list())


def report_accessions(sample: pl.DataFrame, filings: pl.DataFrame) -> set[str]:
    """The sampled reports, and the Shock card items' Sources' reports of the two years before."""
    reports = set(_members(sample, REPORT_COMPONENTS).get_column("accession").to_list())
    cards = sample.filter(pl.col("component") == "shock_cards", pl.col("phase") == ITEM)
    if cards.is_empty():
        return reports
    annual = filings.filter(pl.col("form").is_in(edgar.ANNUAL_REPORT_FORMS)).select(
        "cik", "accession", pl.col("accepted_at").alias("report_accepted_at")
    )
    earlier = (
        cards.select("cik", "accepted_at")
        .join(annual, on="cik")
        .filter(
            pl.col("report_accepted_at") < pl.col("accepted_at"),
            pl.col("report_accepted_at") >= pl.col("accepted_at") - BRAND_YEARS,
        )
    )
    return reports | set(earlier.get_column("accession").to_list())
