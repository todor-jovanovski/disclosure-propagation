"""The results releases expected today, as Events to forecast before they happen (spec 4.4).

A Pre-event forecast is made with what is known before the release, so a live one has no Event
yet. It stands for one that a calendar feed dates to today, at a company in the Universe that has
not released results in the last month. Dates estimated from a company's past releases serve the
app's calendar only: they miss by days too often to forecast the reaction of one.

The forecast log names such an Event `expected-<cik>-<date>`. Once the company has released its
results and they start the Announcement window that was expected, `as_happened` gives the forecast
the Event's own name, by which its outcome and the app find it; a release on another day leaves it
without an outcome.
"""

from datetime import datetime, time, timedelta

import polars as pl

from disprop.sources.edgar import EASTERN
from disprop.steps.events import EVENTS_SCHEMA, reacting_sessions
from disprop.steps.live import eastern_today

PREFIX = "expected-"
# A release this soon after the company's last one is that one, under a date the feed got wrong.
SAME_RELEASE = timedelta(days=30)
# When a release comes out, in Eastern time, where the feed gives only the part of the day.
CLOCK = {"before_open": time(7), "during_session": time(12), "after_close": time(16, 15)}


def expected_releases(
    listed: pl.DataFrame,
    released: pl.DataFrame,
    companies: pl.Series,
    sessions: pl.DataFrame,
    now: datetime,
) -> pl.DataFrame:
    """The releases still to come today, in the shape of the `events` table, known from `now`.

    `listed` holds the feeds' dates (`cik`, `release_date`, `time_of_day`), `released` the results
    releases so far (`cik`, `accepted_at`) and `companies` the Universe's firms. Where the feed
    gives no time, a release comes when the company's last one did, or after the close.
    """
    today = eastern_today(now)
    local = pl.col("accepted_at").dt.convert_time_zone(str(EASTERN))
    usual = (
        released.filter(pl.col("accepted_at") <= now)
        .sort("accepted_at")
        .group_by("cik")
        .agg(local.last().dt.time().alias("usual"), pl.col("accepted_at").last().alias("latest"))
    )
    due = (
        listed.filter(
            pl.col("release_date") == today, pl.col("cik").is_in(companies.unique().implode())
        )
        .unique("cik")
        .join(usual, on="cik", how="left")
        .filter(pl.col("latest").is_null() | (pl.col("latest") < now - SAME_RELEASE))
        .with_columns(
            pl.lit(today)
            .dt.combine(
                pl.coalesce(
                    pl.col("time_of_day").replace_strict(
                        CLOCK, default=None, return_dtype=pl.Time()
                    ),
                    "usual",
                    pl.lit(CLOCK["after_close"]),
                )
            )
            .dt.replace_time_zone(str(EASTERN))
            .dt.convert_time_zone("UTC")
            .cast(pl.Datetime("us", "UTC"))
            .alias("accepted_at")
        )
        .filter(pl.col("accepted_at") > now)
    )
    return (
        reacting_sessions(due.select("cik", "accepted_at"), sessions.sort("close_at"))
        .drop_nulls("reacting")
        .select(
            pl.format("{}{}-{}", pl.lit(PREFIX), "cik", pl.lit(today.isoformat())).alias(
                "event_id"
            ),
            "cik",
            pl.lit("earnings").alias("event_class"),
            pl.lit([], pl.List(pl.String())).alias("material_kinds"),
            pl.lit(today).alias("event_date"),
            pl.lit(0).alias("filing_lag"),
            pl.col("reacting").alias("day0"),
            pl.lit("expected").alias("day0_basis"),
            pl.col("reacting").alias("window_end"),
            pl.lit(now).alias("first_accepted_at"),
            pl.lit([], pl.List(pl.String())).alias("accessions"),
        )
        .cast(pl.Schema(EVENTS_SCHEMA))
        .sort("cik")
    )


def as_happened(logged: pl.DataFrame, events: pl.DataFrame) -> pl.DataFrame:
    """The log's forecasts with those of expected releases under the Events they became: the
    results the company released into the same Day 0."""
    became = events.filter(pl.col("event_class") == "earnings").select(
        pl.col("cik").alias("source_cik"),
        pl.col("day0").alias("session"),
        pl.col("event_id").alias("_became"),
    )
    expected = pl.col("event_id").str.starts_with(PREFIX)
    return (
        logged.join(became, on=["source_cik", "session"], how="left", maintain_order="left")
        .with_columns(
            pl.when(expected)
            .then(pl.coalesce("_became", "event_id"))
            .otherwise("event_id")
            .alias("event_id")
        )
        .drop("_became")
    )
