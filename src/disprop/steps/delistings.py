"""The delistings and the final returns of failed companies as pipeline steps (spec 3.2)."""

import polars as pl

from disprop import checks
from disprop.delistings import (
    DELISTINGS_SCHEMA,
    FINAL_RETURNS_SCHEMA,
    delistings,
    final_returns,
)
from disprop.pipeline import Context, Step
from disprop.steps.events import known_filings
from disprop.steps.universe import NOT_FILING


def _delistings(context: Context, _: str) -> pl.DataFrame:
    universe = context.tables.read("universe", columns=("cik", "session", "exclusion"))
    return delistings(
        known_filings(context),
        # A security still trading once its company has stopped filing carries a reused ticker.
        universe.filter(pl.col("exclusion").ne_missing(NOT_FILING)),
        context.tables.read("sessions"),
    )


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


DELISTINGS = Step(
    name="delistings",
    version="2",
    compute=_delistings,
    partitions=lambda _: ["all"],
    inputs=("filings", "live_filings", "universe", "sessions"),
    checks=(
        checks.schema(DELISTINGS_SCHEMA),
        checks.not_null("cik", "deregistered", "ended_at", "delisted_from"),
        checks.unique("cik", "last_session"),
    ),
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

STEPS = (DELISTINGS, FINAL_RETURNS)
