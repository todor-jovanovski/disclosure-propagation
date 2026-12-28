"""How many delisted companies the ticker map recovers prices for (spec 3.2), by year.

Every operating company that filed a delisting notice and a deregistration with it counts, since
filings alone show those too that the store holds no trades of; blank checks, commodity pools and
funds are left out. It is recovered when its shares traded in the store within 90 days before its
notice. Cover-page tickers became mandatory only in 2019-2021, so earlier years
show the survivorship gap of free data.
"""

from datetime import timedelta

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step
from disprop.steps.universe import EXCLUDED_SIC

RECOVERY_WINDOW = timedelta(days=90)

COVERAGE_SCHEMA: dict[str, pl.DataType] = {
    "year": pl.Int32(),
    "delisted": pl.UInt32(),
    "recovered": pl.UInt32(),
    "coverage": pl.Float64(),
}


def delisting_coverage(delistings: pl.DataFrame, sic_history: pl.DataFrame) -> pl.DataFrame:
    """Per year of the delisting notice: delisted operating companies and those with prices.

    A company first seen trading after its notice was not listed at the time, so it is left out.
    """
    recovered = pl.col("last_session") >= (pl.col("notice") - RECOVERY_WINDOW).dt.date()
    return (
        delistings.filter(
            "deregistered", pl.col("last_session").is_not_null() | pl.col("delisted_to").is_null()
        )
        .sort("notice")
        .join_asof(
            sic_history.sort("known_at"),
            left_on="notice",
            right_on="known_at",
            by="cik",
            check_sortedness=False,
        )
        .filter(pl.col("sic").is_not_null(), ~pl.col("sic").is_in(list(EXCLUDED_SIC)))
        .group_by(pl.col("notice").dt.year().alias("year"))
        .agg(pl.len().alias("delisted"), recovered.fill_null(False).sum().alias("recovered"))
        .with_columns((pl.col("recovered") / pl.col("delisted")).alias("coverage"))
        .cast(pl.Schema(COVERAGE_SCHEMA))
        .sort("year")
    )


def _delisting_coverage(context: Context, _: str) -> pl.DataFrame:
    return delisting_coverage(
        context.tables.read("delistings"),
        context.tables.read("sic_history").select("cik", "known_at", "sic"),
    )


DELISTING_COVERAGE = Step(
    name="delisting_coverage",
    version="4",
    compute=_delisting_coverage,
    partitions=lambda _: ["all"],
    inputs=("delistings", "sic_history"),
    checks=(checks.schema(COVERAGE_SCHEMA), checks.unique("year")),
)

STEPS = (DELISTING_COVERAGE,)
