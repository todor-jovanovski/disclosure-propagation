"""Event pairs and their outcomes as pipeline steps (spec 4.3, 10).

`event_pairs` reads no return, so it runs as soon as Links and Events exist; `outcomes` joins
returns to Events, so it refuses to run before the Pre-registration tag (ADR-0015).
"""

import polars as pl

from disprop import checks
from disprop.outcomes import OUTCOMES_SCHEMA, outcomes
from disprop.pairs import NEWS_FORMS, PAIRS_SCHEMA, confirmed_delistings, event_pairs
from disprop.pipeline import Context, Step
from disprop.preregistration import require_frozen
from disprop.steps.abnormal import benchmark_inputs
from disprop.steps.events import reacting_sessions
from disprop.steps.network import renewal_periods


def _every_event(context: Context, corpus: str) -> pl.DataFrame:
    """Every firm's Events: all filers' 8-K Events that need no classification, and the corpus's
    classified ones."""
    filed = (
        context.tables.read("event_filings")
        .filter(~pl.col("needs_classification"))
        .select("cik", "day0", "window_end")
    )
    corpus_events = context.tables.read("events", [corpus]).select("cik", "day0", "window_end")
    return pl.concat([filed, corpus_events]).unique()


def _event_pairs(context: Context, corpus: str) -> pl.DataFrame:
    tables = context.tables
    links = renewal_periods(tables)
    if links is None:
        return pl.DataFrame(schema=PAIRS_SCHEMA)
    evidence, periods = links
    universe = tables.read(
        "universe", columns=("session", "cik", "in_universe", "sic", "market_cap", "close")
    )
    filings = tables.read("filings", columns=("cik", "form", "accepted_at"))
    sessions = tables.read("sessions", columns=("session", "close_at"))
    headlines = (
        tables.read("company_headlines", columns=("cik", "created_at"))
        if tables.partitions("company_headlines")
        else pl.DataFrame(schema={"cik": pl.Int64(), "created_at": pl.Datetime("us", "UTC")})
    )
    return event_pairs(
        tables.read("events", [corpus]),
        periods,
        confirmed_delistings(filings),
        evidence,
        universe,
        _every_event(context, corpus),
        reacting_sessions(filings.filter(pl.col("form").is_in(NEWS_FORMS)), sessions),
        headlines,
        sessions,
    )


def _outcomes(context: Context, corpus: str) -> pl.DataFrame:
    require_frozen()
    tables = context.tables
    events = tables.read("events", [corpus]).select("event_id", "cik", "day0", "window_end")
    pairs = tables.read("event_pairs", [corpus]).select("event_id", "cik", "role")
    measured = pl.concat(
        [
            events.select("event_id", "cik", pl.lit("source").alias("role")),
            pairs.unique(["event_id", "cik", "role"]),
        ]
    ).join(events.select("event_id", "day0", "window_end"), on="event_id")
    returns, market, factors = benchmark_inputs(context)
    universe = tables.read("universe", columns=("session", "cik", "security", "close", "volume"))
    return outcomes(
        measured,
        universe,
        returns,
        market,
        factors,
        tables.read("sessions"),
        tables.read("final_returns"),
    )


EVENT_PAIRS = Step(
    name="event_pairs",
    version="1",
    compute=_event_pairs,
    partitions=lambda context: [context.settings.corpus],
    inputs=(
        "events",
        "link_evidence",
        "resolved_link_records",
        "annual_reports",
        "filings",
        "universe",
        "event_filings",
        "sessions",
        "company_headlines",
    ),
    checks=(
        checks.schema(PAIRS_SCHEMA),
        checks.not_null("event_id", "source_cik", "cik", "role", "own_event"),
    ),
)

OUTCOMES = Step(
    name="outcomes",
    version="1",
    compute=_outcomes,
    partitions=lambda context: [context.settings.corpus],
    inputs=(
        "events",
        "event_pairs",
        "universe",
        "daily_returns",
        "securities",
        "french_factors",
        "final_returns",
        "sessions",
    ),
    checks=(
        checks.schema(OUTCOMES_SCHEMA),
        checks.not_null("event_id", "cik", "role", "qualified"),
        checks.unique("event_id", "cik", "role"),
    ),
)

STEPS = (EVENT_PAIRS, OUTCOMES)
