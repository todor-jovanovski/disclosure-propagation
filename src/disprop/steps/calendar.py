"""The NYSE trading calendar: every session with its open and close, including early closes."""

from datetime import UTC, datetime

import exchange_calendars
import polars as pl

from disprop import checks
from disprop.pipeline import Context, Step

FIRST_SESSION_YEAR = 2014

SESSIONS_SCHEMA: dict[str, pl.DataType] = {
    "session": pl.Date(),
    "open_at": pl.Datetime("us", "UTC"),
    "close_at": pl.Datetime("us", "UTC"),
}


def _sessions(_: Context, __: str) -> pl.DataFrame:
    last_year = datetime.now(UTC).year + 1
    calendar = exchange_calendars.get_calendar(
        "XNYS", start=f"{FIRST_SESSION_YEAR}-01-01", end=f"{last_year}-12-31"
    )
    schedule = calendar.schedule.reset_index(names="session")
    return (
        pl.DataFrame(schedule[["session", "open", "close"]])
        .select(
            pl.col("session").cast(pl.Date),
            pl.col("open").dt.convert_time_zone("UTC").dt.cast_time_unit("us").alias("open_at"),
            pl.col("close").dt.convert_time_zone("UTC").dt.cast_time_unit("us").alias("close_at"),
        )
        .sort("session")
    )


SESSIONS = Step(
    name="sessions",
    # The calendar library's version is part of the step's, so new holidays recompute it.
    version=f"1-{exchange_calendars.__version__}",
    compute=_sessions,
    partitions=lambda _: ["all"],
    checks=(
        checks.schema(SESSIONS_SCHEMA),
        checks.unique("session"),
        checks.not_null("session", "open_at", "close_at"),
    ),
)

STEPS = (SESSIONS,)
