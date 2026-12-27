"""The final returns of performance delistings as a pipeline step (spec 3.2)."""

import polars as pl

from disprop import checks
from disprop.delistings import FINAL_RETURNS_SCHEMA, final_returns
from disprop.pipeline import Context, Step


def _final_returns(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    equity = tables.read("securities").filter(pl.col("kind") == "equity")
    closes = tables.read("daily_returns", columns=("security", "session", "close"))
    return final_returns(
        closes.join(equity.select("security").unique(), on="security", how="semi"),
        tables.read("security_owners")
        .filter(pl.col("status") == "matched")
        .select("cik", "security")
        .unique(),
        equity.select("security", "symbol").unique(),
        tables.read("filings", columns=("cik", "form", "accession", "accepted_at", "items")),
        tables.read("corporate_actions"),
        tables.read("listings"),
    )


FINAL_RETURNS = Step(
    name="final_returns",
    version="1",
    compute=_final_returns,
    partitions=lambda _: ["all"],
    inputs=(
        "daily_returns",
        "securities",
        "security_owners",
        "filings",
        "corporate_actions",
        "listings",
    ),
    checks=(
        checks.schema(FINAL_RETURNS_SCHEMA),
        checks.not_null(*FINAL_RETURNS_SCHEMA),
        checks.unique("security"),
        checks.in_range("final_return", -1.0, 0.0),
    ),
)

STEPS = (FINAL_RETURNS,)
