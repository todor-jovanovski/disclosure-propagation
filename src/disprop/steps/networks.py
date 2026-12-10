"""Baseline networks per Source Event (spec 5.7): the return-correlation partners."""

from collections import defaultdict

import polars as pl

from disprop import checks
from disprop.baseline_networks import (
    LEAD_SESSIONS,
    WINDOW_SESSIONS,
    return_matrix,
    top_partners,
)
from disprop.pipeline import Context, Step

CORRELATION_PARTNERS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    # The last session of the correlation window, 21 sessions before an Event's Day 0.
    "as_of": pl.Date(),
    "partner": pl.Int64(),
    "rank": pl.Int32(),
    "correlation": pl.Float64(),
}


def correlation_partners(returns: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """Each Source's most correlated companies as of 21 sessions before each Event's Day 0.

    `returns` holds the Universe's (cik, session, ret); `events` (cik, day0).
    """
    sessions, ciks, matrix = return_matrix(returns)
    row_of = {session: row for row, session in enumerate(sessions)}
    column_of = {cik: column for column, cik in enumerate(ciks)}
    sources_by_end: dict[int, set[int]] = defaultdict(set)
    for cik, day0 in events.select("cik", "day0").unique().iter_rows():
        row, column = row_of.get(day0), column_of.get(cik)
        if row is None or column is None or row - LEAD_SESSIONS < WINDOW_SESSIONS - 1:
            continue
        sources_by_end[row - LEAD_SESSIONS].add(column)
    found = []
    for end, sources in sorted(sources_by_end.items()):
        window = matrix[end - WINDOW_SESSIONS + 1 : end + 1]
        found.extend(
            {
                "cik": ciks[source],
                "as_of": sessions[end],
                "partner": ciks[partner],
                "rank": rank,
                "correlation": correlation,
            }
            for source, partner, rank, correlation in top_partners(window, sorted(sources))
        )
    return pl.DataFrame(found, schema=CORRELATION_PARTNERS_SCHEMA)


def _correlation_partners(context: Context, _: str) -> pl.DataFrame:
    returns = (
        pl.scan_parquet(context.tables.glob("universe"))
        .filter(pl.col("in_universe"))
        .select("cik", "session", "ret")
        .collect()
    )
    events = context.tables.read("event_filings").select("cik", "day0")
    return correlation_partners(returns, events).sort("cik", "as_of", "rank")


CORRELATION_PARTNERS = Step(
    name="correlation_partners",
    version="1",
    compute=_correlation_partners,
    partitions=lambda _: ["all"],
    inputs=("universe", "event_filings"),
    checks=(
        checks.schema(CORRELATION_PARTNERS_SCHEMA),
        checks.not_null("cik", "as_of", "partner", "rank", "correlation"),
        checks.unique("cik", "as_of", "partner"),
        checks.in_range("correlation", -1.0001, 1.0001),
    ),
)

STEPS = (CORRELATION_PARTNERS,)
