"""Events in 8-K filings, with Day 0, the Announcement window and the Filing lag (spec 4.1-4.2).

Earnings Events are 8-Ks containing Item 2.02. Material Events are 8-Ks without it that report an
occurrence material by definition. Item 5.02 reports any officer or director change, so an 8-K
whose only material item is 5.02 stays a candidate until a CEO or CFO change is confirmed.
Foreign private issuers' 6-K earnings releases join once they are classified from their text.

Timing uses the acceptance date in Eastern time, not EDGAR's filing date, which moves filings
accepted after 17:30 to the next business day. An Event whose filer-stated Event date precedes
acceptance by one to four trading days, within the Form 8-K deadline, reached the market before its
filing, so its Day 0 is the Event date and its window runs through the first session after
acceptance; Material Events are timed from the Event date whenever the lag is within the deadline.
A longer lag marks the Event date as unreliable (filers sometimes enter the fiscal period's end),
so Day 0 falls back to the first session after acceptance.
"""

import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step

EARNINGS_ITEM = "2.02"
MATERIAL_ITEMS = {
    "1.03": "bankruptcy",
    "1.05": "cybersecurity_incident",
    "2.05": "exit_costs",
    "2.06": "impairment",
    "4.02": "non_reliance",
    "5.02": "officer_change",
}
# Form 8-K is due within four business days of the event it reports.
MAX_FILING_LAG = 4
EASTERN = "America/New_York"

EVENTS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "event_class": pl.String(),
    "material_kinds": pl.List(pl.String()),
    "needs_classification": pl.Boolean(),
    "items": pl.List(pl.String()),
    "accepted_at": pl.Datetime("us", "UTC"),
    "event_date": pl.Date(),
    "filing_lag": pl.Int32(),
    "day0": pl.Date(),
    "day0_basis": pl.String(),
    "window_end": pl.Date(),
}


def _session_on_or_after(
    frame: pl.DataFrame, sessions: pl.DataFrame, date_column: str, prefix: str
) -> pl.DataFrame:
    """Add the first session on or after a date, and its ordinal, as `<prefix>_session`."""
    lookup = sessions.select(
        pl.col("session").alias(date_column),
        pl.col("session").alias(f"{prefix}_session"),
        pl.col("ordinal").cast(pl.Int32).alias(f"{prefix}_ordinal"),
    )
    return frame.sort(date_column).join_asof(lookup, on=date_column, strategy="forward")


def find_events(filings: pl.DataFrame, sessions: pl.DataFrame) -> pl.DataFrame:
    sessions = sessions.sort("session").with_row_index("ordinal")
    candidates = (
        filings.filter(pl.col("form") == "8-K")
        .with_columns(
            pl.col("items")
            .list.eval(pl.element().replace_strict(MATERIAL_ITEMS, default=None).drop_nulls())
            .alias("material_kinds"),
            pl.col("items").list.contains(EARNINGS_ITEM).alias("is_earnings"),
            pl.col("accepted_at").dt.convert_time_zone(EASTERN).dt.date().alias("accepted_date"),
        )
        .filter(pl.col("is_earnings") | (pl.col("material_kinds").list.len() > 0))
        .with_columns(
            pl.when("is_earnings")
            .then(pl.lit("earnings"))
            .otherwise(pl.lit("material"))
            .alias("event_class"),
            # The filer-stated date of the occurrence, which cannot be later than the filing.
            pl.min_horizontal(pl.coalesce("report_date", "accepted_date"), "accepted_date").alias(
                "event_date"
            ),
        )
    )
    # The first session whose close comes after acceptance is the first that could react.
    reacting = sessions.select("close_at", pl.col("session").alias("window_end"))
    timed = candidates.sort("accepted_at").join_asof(
        reacting,
        left_on="accepted_at",
        right_on="close_at",
        strategy="forward",
        allow_exact_matches=False,
    )
    dated = _session_on_or_after(timed, sessions, "event_date", "event")
    dated = _session_on_or_after(dated, sessions, "accepted_date", "accepted")
    lag = pl.col("accepted_ordinal") - pl.col("event_ordinal")
    from_event_date = (lag <= MAX_FILING_LAG) & ((pl.col("event_class") == "material") | (lag >= 1))
    return (
        dated.with_columns(
            lag.alias("filing_lag"),
            pl.when(from_event_date)
            .then(pl.col("event_session"))
            .otherwise(pl.col("window_end"))
            .alias("day0"),
            pl.when(from_event_date)
            .then(pl.lit("event_date"))
            .otherwise(pl.lit("acceptance"))
            .alias("day0_basis"),
            (
                (pl.col("event_class") == "material")
                & (pl.col("material_kinds") == pl.lit(["officer_change"]))
            ).alias("needs_classification"),
        )
        .select(EVENTS_SCHEMA.keys())
        .cast(pl.Schema(EVENTS_SCHEMA))
        .sort("accepted_at", "cik", "accession")
    )


def _events(context: Context, _: str) -> pl.DataFrame:
    return find_events(context.tables.read("filings"), context.tables.read("sessions"))


EVENTS = Step(
    name="events",
    version="2",
    compute=_events,
    partitions=lambda _: ["all"],
    inputs=("filings", "sessions"),
    checks=(
        checks.schema(EVENTS_SCHEMA),
        checks.not_null("cik", "accession", "accepted_at", "event_date", "day0", "window_end"),
        checks.unique("cik", "accession"),
        checks.in_range("filing_lag", 0),
    ),
)

STEPS = (EVENTS,)
