"""The live forecasts' loop (spec 15): it reads the new Events and forecasts them.

It runs beside the live loop, since typing a disclosure takes minutes and polling must not wait.
When the live loop has added filings, or a night has brought prices and the day's calendar, it
runs the backfill's own steps on the live corpus, which holds the Universe's disclosures of the
last `LIVE_DAYS`, forecasts what is due with the latest model, the releases expected that day
among it, appends each forecast to the Prospective forecast log and publishes. After midnight UTC
it closes the day before in the log and commits the hash.
"""

import logging
import subprocess
import time as clock
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime

import polars as pl

from disprop.api.publish import publish
from disprop.api.settings import ApiSettings
from disprop.forecast.expected import as_happened
from disprop.forecast.product import LIVE_FORECASTS_SCHEMA, live_forecasts
from disprop.forecast.prospective import HASHES, ForecastLog, commit
from disprop.forecast.tasks import TASKS
from disprop.live.loop import only_loop
from disprop.pipeline import Context, Runner
from disprop.preregistration import checkout
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.sources import RATE_LIMITS
from disprop.stages import DISCLOSURE_STEPS, DOCUMENT_STEPS, LINK_STEPS, ROW_STEPS, run_stage
from disprop.tables import Tables

log = logging.getLogger(__name__)

LIVE = "live"
CHECK_SECONDS = 30
# What the live corpus's Events and rows are rebuilt from when a filing arrives.
FILING_STEPS = (
    "disclosures",
    "disclosure_documents",
    "disclosure_screens",
    "annual_reports",
    *DISCLOSURE_STEPS,
    *ROW_STEPS,
    "outcomes",
    "past_outcomes",
)
# Once a night brought prices, the annual reports filed since are read for Links first.
NIGHTLY_STEPS = (*DOCUMENT_STEPS, "brand_names", *LINK_STEPS, *FILING_STEPS)
WATCHED = ("live_filings", "universe", "earnings_dates", "product_models")


@dataclass(frozen=True)
class ForecastReport:
    made: int
    published: bool
    closed: list[date]


class ForecastLoop:
    def __init__(
        self, settings: ApiSettings, now: Callable[[], datetime] = lambda: datetime.now(UTC)
    ) -> None:
        self._now = now
        self._settings = settings.model_copy(update={"corpus": LIVE})
        self.log = ForecastLog(settings.forecast_log_dir, checkout() / HASHES)
        self._seen: dict[str, str] | None = None
        # Unknown until the first cycle, since the loop may have stopped before a commit.
        self._committed = False

    def runner(self) -> Runner:
        context = Context(
            settings=self._settings,
            tables=Tables(self._settings.tables_dir),
            raw=RawStore(self._settings.raw_dir),
            rate_limits=RATE_LIMITS,
        )
        return Runner(build_registry(), context)

    def run(self, cycles: int | None = None, sleep: Callable[[float], None] = clock.sleep) -> None:
        with only_loop(self._settings.state_path.with_name("forecasts.lock")):
            done = 0
            while cycles is None or done < cycles:
                try:
                    self.cycle()
                except Exception:
                    log.exception("forecast cycle failed")
                done += 1
                if cycles is None or done < cycles:
                    sleep(CHECK_SECONDS)

    def cycle(self) -> ForecastReport:
        """Close past days, and if anything a forecast reads has changed, forecast and publish."""
        closed = self.log.close(self._now().date())
        if closed or not self._committed:
            self._commit()
        runner = self.runner()
        tables = runner.context.tables
        seen = {dataset: tables.digest(dataset) for dataset in WATCHED}
        if seen == self._seen:
            return ForecastReport(0, False, closed)
        priced = self._seen is None or seen["universe"] != self._seen["universe"]
        run_stage(runner, NIGHTLY_STEPS if priced else FILING_STEPS)
        # Reading the disclosures can take long, so the forecasts take the time from here.
        made = self.forecast(runner.context, self._now())
        publish(tables, self._settings.serving_path)
        self._seen = seen
        log.info("forecast cycle: %d forecasts made", made)
        return ForecastReport(made, True, closed)

    def _commit(self) -> None:
        """Commit the closed days' hashes. The forecasts do not wait for a repository that cannot
        take the commit, as one in the middle of a rebase: a later cycle tries again."""
        self._committed = False
        try:
            commit(checkout(), self.log.hashes)
        except subprocess.CalledProcessError as error:
            log.warning("the forecast log's hashes are not committed yet: %s", error.stderr)
            return
        self._committed = True

    def forecast(self, context: Context, now: datetime) -> int:
        """Append the forecasts due to the log, then serve the log with the outcomes known."""
        made = 0
        for task in TASKS:
            new = live_forecasts(context, LIVE, task, self.log.read(), now)
            if new.height:
                self.log.append(new)
                made += new.height
        logged = with_realized(
            as_happened(self.log.read(), context.tables.read("events", [LIVE])),
            context.tables.read("outcomes", [LIVE]),
        )
        context.tables.write("live_forecasts", LIVE, logged, f"log of {now.isoformat()}")
        return made


def with_realized(logged: pl.DataFrame, outcomes: pl.DataFrame) -> pl.DataFrame:
    """The logged forecasts with the outcomes known by now, which the log itself never holds."""
    known = pl.concat(
        [
            outcomes.select(
                "event_id",
                "cik",
                "role",
                pl.lit(str(task.moment)).alias("moment"),
                pl.lit(task.outcome).alias("outcome"),
                pl.col(task.column).alias("realized"),
            )
            for task in TASKS
        ]
    ).filter(pl.col("realized").is_not_null())
    return (
        logged.drop("realized")
        .join(known, on=["event_id", "cik", "role", "moment", "outcome"], how="left")
        .select(LIVE_FORECASTS_SCHEMA.keys())
    )
