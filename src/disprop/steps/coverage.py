"""How many delisted companies the ticker map recovers prices for (spec 3.2), by year.

A company counts as delisted when a delisting notice (Form 25 or 25-NSE) is followed within
four months by the deregistration of its securities (Form 15), so a delisted warrant or preferred
issue of a company that stays listed does not count. Blank checks, commodity pools and funds are
left out. A delisted company is recovered when one of its matched equity securities traded within
90 days before its notice. Cover-page tickers became mandatory only in 2019-2021, so earlier years
show the survivorship gap of free data.
"""

from datetime import timedelta

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.universe import EXCLUDED_SIC

DELISTING_FORMS = ("25", "25-NSE")
DEREGISTRATION_FORMS = ("15-12B", "15-12G", "15-15D")
DEREGISTRATION_WINDOW = timedelta(days=120)
RECOVERY_WINDOW = timedelta(days=90)

COVERAGE_SCHEMA: dict[str, pl.DataType] = {
    "year": pl.Int32(),
    "delisted": pl.UInt32(),
    "recovered": pl.UInt32(),
    "coverage": pl.Float64(),
}


def delisted_companies(filings: pl.DataFrame, sic_history: pl.DataFrame) -> pl.DataFrame:
    """Operating companies whose delisting notice was followed by deregistration: (cik, notice)."""
    notices = (
        filings.filter(pl.col("form").is_in(DELISTING_FORMS))
        .group_by("cik")
        .agg(pl.col("accepted_at").max().alias("notice"))
    )
    deregistered = (
        notices.join(filings.filter(pl.col("form").is_in(DEREGISTRATION_FORMS)), on="cik")
        .filter(
            pl.col("accepted_at").is_between(
                pl.col("notice") - timedelta(days=30), pl.col("notice") + DEREGISTRATION_WINDOW
            )
        )
        .select("cik", "notice")
        .unique()
    )
    sic = (
        deregistered.sort("notice")
        .join_asof(
            sic_history.sort("known_at"),
            left_on="notice",
            right_on="known_at",
            by="cik",
            check_sortedness=False,
        )
        .select("cik", "notice", "sic")
    )
    return sic.filter(
        pl.col("sic").is_not_null() & ~pl.col("sic").is_in(list(EXCLUDED_SIC))
    ).select("cik", "notice")


def delisting_coverage(
    delisted: pl.DataFrame, owners: pl.DataFrame, securities: pl.DataFrame
) -> pl.DataFrame:
    """Per year of the delisting notice: delisted companies and those with recovered prices."""
    traded_until = owners.filter(pl.col("status") == "matched").join(
        securities.filter(pl.col("kind") == "equity").select("security", "last_session").unique(),
        on="security",
    )
    recovered = (
        delisted.join(traded_until, on="cik")
        .filter(pl.col("last_session") >= (pl.col("notice") - RECOVERY_WINDOW).dt.date())
        .select("cik", "notice")
        .unique()
        .with_columns(pl.lit(True).alias("recovered"))
    )
    return (
        delisted.join(recovered, on=["cik", "notice"], how="left")
        .group_by(pl.col("notice").dt.year().alias("year"))
        .agg(pl.len().alias("delisted"), pl.col("recovered").sum().alias("recovered"))
        .with_columns((pl.col("recovered") / pl.col("delisted")).alias("coverage"))
        .cast(pl.Schema(COVERAGE_SCHEMA))
        .sort("year")
    )


def _delisting_coverage(context: Context, _: str) -> pl.DataFrame:
    delisted = delisted_companies(
        context.tables.read("filings").select("cik", "form", "accepted_at"),
        context.tables.read("sic_history").select("cik", "known_at", "sic"),
    )
    return delisting_coverage(
        delisted, context.tables.read("security_owners"), context.tables.read("securities")
    )


DELISTING_COVERAGE = Step(
    name="delisting_coverage",
    version="2",
    compute=_delisting_coverage,
    partitions=lambda _: ["all"],
    inputs=("filings", "sic_history", "security_owners", "securities"),
    checks=(checks.schema(COVERAGE_SCHEMA), checks.unique("year")),
)

STEPS = (DELISTING_COVERAGE,)
