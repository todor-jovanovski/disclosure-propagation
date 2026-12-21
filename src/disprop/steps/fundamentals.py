"""H1's tables (spec 9.2): revenue growth, the quarterly Supply pairs with their controls, and the
panel joining the two.

`revenue_growth` describes companies alone and `h1_pairs` reads no revenue, so both run before the
Pre-registration; `h1_panel` joins growth to the pairs, which is H1's test, so it refuses to run
before the tag, as `outcomes` does (ADR-0015).
"""

import polars as pl

from disprop import checks
from disprop.fundamentals import (
    H1_PAIRS_SCHEMA,
    H1_PANEL_SCHEMA,
    REVENUE_GROWTH_SCHEMA,
    h1_pairs,
    h1_panel,
    quarters_between,
    revenue_growth,
)
from disprop.pairs import confirmed_delistings
from disprop.pipeline import Context, Step
from disprop.preregistration import require_frozen
from disprop.steps.network import renewal_periods

_FACT_COLUMNS = (
    "cik",
    "concept",
    "unit",
    "period_start",
    "period_end",
    "value",
    "accession",
    "filed",
)


def _revenue_growth(context: Context, _: str) -> pl.DataFrame:
    return revenue_growth(context.tables.read("xbrl_facts", columns=_FACT_COLUMNS))


def _h1_pairs(context: Context, _: str) -> pl.DataFrame:
    tables = context.tables
    links = renewal_periods(tables)
    if links is None:
        return pl.DataFrame(schema=H1_PAIRS_SCHEMA)
    evidence, periods = links
    universe = tables.read(
        "universe", columns=("session", "cik", "in_universe", "sic", "market_cap")
    )
    quarters = quarters_between(evidence, universe.get_column("session").unique().to_list())
    return h1_pairs(
        quarters,
        periods,
        confirmed_delistings(tables.read("filings", columns=("cik", "form", "accepted_at"))),
        evidence,
        universe,
    )


def _h1_panel(context: Context, corpus: str) -> pl.DataFrame:
    require_frozen()
    return h1_panel(
        context.tables.read("h1_pairs", [corpus]), context.tables.read("revenue_growth")
    )


REVENUE_GROWTH = Step(
    name="revenue_growth",
    version="1",
    compute=_revenue_growth,
    partitions=lambda _: ["all"],
    inputs=("xbrl_facts",),
    checks=(
        checks.schema(REVENUE_GROWTH_SCHEMA),
        checks.not_null("cik", "quarter", "revenue", "year_ago", "growth", "filed"),
        checks.unique("cik", "quarter"),
    ),
)

H1_PAIRS = Step(
    name="h1_pairs",
    version="1",
    compute=_h1_pairs,
    partitions=lambda context: [context.settings.corpus],
    inputs=("link_evidence", "resolved_link_records", "annual_reports", "filings", "universe"),
    checks=(
        checks.schema(H1_PAIRS_SCHEMA),
        checks.not_null("quarter", "cik", "customer_cik", "role"),
    ),
)

H1_PANEL = Step(
    name="h1_panel",
    version="1",
    compute=_h1_panel,
    partitions=lambda context: [context.settings.corpus],
    inputs=("h1_pairs", "revenue_growth"),
    checks=(
        checks.schema(H1_PANEL_SCHEMA),
        checks.not_null("quarter", "cik", "customer_cik", "role", "growth", "customer_growth"),
    ),
)

STEPS = (REVENUE_GROWTH, H1_PAIRS, H1_PANEL)
