"""Event pairs and their outcomes as pipeline steps (spec 4.3, 10).

`event_pairs` reads no return, so it runs as soon as Links and Events exist; `outcomes` joins
returns to Events, so it refuses to run before the Pre-registration tag (ADR-0015).
"""

from pathlib import Path

import polars as pl

from disprop import checks
from disprop.network import LINKS_SCHEMA, validity_periods
from disprop.outcomes import OUTCOMES_SCHEMA, outcomes
from disprop.pairs import PAIRS_SCHEMA, confirmed_delistings, event_pairs
from disprop.pipeline import Context, Step
from disprop.preregistration import require_frozen
from disprop.steps.abnormal import benchmark_inputs


def _repository() -> Path:
    """The checkout this code runs from, whose tags record the Pre-registration."""
    here = Path(__file__).resolve()
    return next((parent for parent in here.parents if (parent / ".git").exists()), Path.cwd())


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
    read = set(tables.partitions("resolved_link_records"))
    if not read or not tables.partitions("link_evidence"):
        return pl.DataFrame(schema=PAIRS_SCHEMA)
    evidence = tables.read("link_evidence")
    reports = (
        tables.read("annual_reports")
        .filter(pl.col("accession").is_in(sorted(read)))
        .select("cik", "accepted_at")
        .unique()
    )
    # Renewal periods only: a delisting ends a Link at an Event only once it was confirmed then.
    periods = validity_periods(
        evidence,
        reports,
        pl.DataFrame(schema={"cik": pl.Int64(), "ended_at": LINKS_SCHEMA["valid_to"]}),
    )
    universe = tables.read(
        "universe", columns=("session", "cik", "in_universe", "sic", "market_cap", "close")
    )
    return event_pairs(
        tables.read("events", [corpus]),
        periods,
        confirmed_delistings(tables.read("filings", columns=("cik", "form", "accepted_at"))),
        evidence,
        universe,
        _every_event(context, corpus),
    )


def _outcomes(context: Context, corpus: str) -> pl.DataFrame:
    require_frozen(_repository())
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
    return outcomes(measured, universe, returns, market, factors, tables.read("sessions"))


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
        "sessions",
    ),
    checks=(
        checks.schema(OUTCOMES_SCHEMA),
        checks.not_null("event_id", "cik", "role", "qualified"),
        checks.unique("event_id", "cik", "role"),
    ),
)

STEPS = (EVENT_PAIRS, OUTCOMES)
