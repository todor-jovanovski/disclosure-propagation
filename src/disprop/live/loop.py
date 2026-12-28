"""The live loop (spec 15, ADR-0025): it polls EDGAR, publishes what is new, and wakes the devices.

Each cycle runs the `feed_listings` and `live_filings` steps on the filing dates still open to the
Latest Filings feed, and when a filing joined, rebuilds `event_filings`, publishes the serving
database and sends a silent push if the user has updates no push has announced. Pushes go at
least `PUSH_SPACING` apart, within Apple's advice for background notifications, and a push held
back goes with the next cycle after it. Past filing dates are rechecked every `PAST_DAYS_EVERY`
until EDGAR's daily index closes them. Every `HEADLINES_EVERY` it fetches the news headlines
published since, which Alpaca's source posts in batches about every half hour, and the next publish
carries them. Once a night, after the last session's daily bars are final and before EDGAR opens,
it fetches those bars, rebuilds the price tables the serving database reads, fetches the coming
releases with consensus and Implied moves, and publishes.

The steps are the backfill's own (ADR-0017), so the live system serves exactly what the research
computes.
"""

import fcntl
import logging
import time as clock
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Protocol

from disprop.api import responses
from disprop.api.models import Device
from disprop.api.publish import publish
from disprop.api.serving import Serving
from disprop.api.settings import ApiSettings
from disprop.api.state import DeviceStore, HoldingsStore, LiveState
from disprop.live.push import NOT_REGISTERED, Ticket
from disprop.pipeline import Context, RunFailedError, Runner
from disprop.raw import RawStore
from disprop.registry import build_registry
from disprop.sources import RATE_LIMITS, edgar
from disprop.steps.live import eastern_today, live_days, open_days
from disprop.tables import Tables

log = logging.getLogger(__name__)

POLL_SECONDS = 30
PAST_DAYS_EVERY = timedelta(minutes=10)
HEADLINES_EVERY = timedelta(minutes=30)
PUSH_SPACING = timedelta(minutes=20)
# Expo advises asking for receipts a quarter of an hour after sending, and keeps them a day.
RECEIPT_DELAY = timedelta(minutes=15)
RECEIPTS_KEPT = timedelta(days=1)
# How far back a push looks for updates it has not announced.
UPDATES_LOOKBACK = timedelta(days=1)
UPDATES_LIMIT = 200
# In Eastern time: the last session's daily bars are final once its date has passed, and EDGAR
# accepts no filings until it opens at 06:00, so the refresh, which holds up the polls for about
# half an hour, runs between the two: it starts by `NIGHTLY_BY`, an hour before EDGAR opens, and a
# night it missed, as while the machine was down, waits for the next rather than holding up the
# day's filings.
NIGHTLY_AT = time(1, 0)
NIGHTLY_BY = time(5, 0)
# The steps between the daily bars and the serving database's prices, in dependency order.
NIGHTLY_STEPS = (
    "query_histories",
    "security_bars",
    "security_owners",
    "securities",
    "daily_returns",
    "universe",
    "delistings",
    "baseline_ranges",
    "baseline_coverage",
    "correlation_partners",
)


class Pusher(Protocol):
    """What sends the pushes: Expo's service (`disprop.live.push.ExpoPush`)."""

    def send(self, devices: Sequence[Device], sent_at: datetime) -> list[Ticket]: ...

    def receipts(self, ticket_ids: Sequence[str]) -> dict[str, str | None]: ...


@dataclass(frozen=True)
class CycleReport:
    computed: int
    published: bool
    pushed: int


class LoopRunningError(RuntimeError):
    pass


@contextmanager
def only_loop(path: Path) -> Iterator[None]:
    """Hold a store's live loop lock: two loops would publish over each other and push twice."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a") as handle:
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise LoopRunningError(f"a live loop already runs on this store ({path})") from None
        yield


class LiveLoop:
    def __init__(self, settings: ApiSettings, pusher: Pusher | None) -> None:
        self._settings = settings
        self._pusher = pusher
        self._holdings = HoldingsStore(settings.state_path)
        self._devices = DeviceStore(settings.state_path)
        self._state = LiveState(settings.state_path)
        self._serving = Serving(settings.serving_path)
        self._past_checked: datetime | None = None
        self._headlines_at: datetime | None = None
        # The live filings and the headlines as last published; None publishes on the first cycle.
        self._published: tuple[str, str] | None = None

    def runner(self) -> Runner:
        """A runner with a fresh context, so each cycle reads the feed anew."""
        context = Context(
            settings=self._settings,
            tables=Tables(self._settings.tables_dir),
            raw=RawStore(self._settings.raw_dir),
            rate_limits=RATE_LIMITS,
        )
        return Runner(build_registry(), context)

    def run(self, cycles: int | None = None, sleep: Callable[[float], None] = clock.sleep) -> None:
        """Cycle until stopped, or `cycles` times; a failed cycle is recorded and the next runs."""
        with only_loop(self._settings.state_path.with_name("live.lock")):
            self._cycles(cycles, sleep)

    def _cycles(self, cycles: int | None, sleep: Callable[[float], None]) -> None:
        done = 0
        while cycles is None or done < cycles:
            started = clock.monotonic()
            now = datetime.now(UTC)
            try:
                if self.nightly_due(now):
                    self.nightly(now)
                    # The refresh takes about half an hour.
                    now = datetime.now(UTC)
                if self.headlines_due(now):
                    self.refresh_headlines(now)
                report = self.cycle(now)
                if report.computed or report.pushed:
                    log.info(
                        "cycle: %d dates read, %s, %d devices woken",
                        report.computed,
                        "published" if report.published else "nothing new",
                        report.pushed,
                    )
            except Exception as error:
                log.exception("live cycle failed")
                self._state.record_poll(now, f"{type(error).__name__}: {error}"[:500])
            done += 1
            if cycles is None or done < cycles:
                sleep(max(0.0, POLL_SECONDS - (clock.monotonic() - started)))

    def cycle(self, now: datetime) -> CycleReport:
        """Read the open filing dates, publish if a filing joined, and wake the devices.

        Dates that failed, as when EDGAR answers with errors for longer than the retries last,
        are reported after the others are published, and retried in the next cycle.
        """
        runner = self.runner()
        tables = runner.context.tables
        today = eastern_today(now)
        due = [day for day in live_days(runner.context, now) if date.fromisoformat(day) >= today]
        if self._past_checked is None or now - self._past_checked >= PAST_DAYS_EVERY:
            due = open_days(runner.context, now) + due
            self._past_checked = now
        failure: RunFailedError | None = None
        computed = 0
        # The filings the feed lists, then their index pages: those of filings it listed before
        # are read even if this poll of the feed failed.
        for step in ("feed_listings", "live_filings"):
            try:
                computed = len(runner.run(step, due, force=True).computed)
            except RunFailedError as error:
                failure, computed = failure or error, len(due) - len(error.errors)
                if any(date.fromisoformat(day) < today for day in error.errors):
                    self._past_checked = None
        published = False
        digest = (tables.digest("live_filings"), tables.digest("company_headlines"))
        if digest != self._published or not self._settings.serving_path.exists():
            runner.run("event_filings")
            publish(tables, self._settings.serving_path)
            self._published, published = digest, True
        pushed = self.push(now)
        self.check_receipts(now)
        if failure is not None:
            raise failure
        self._state.record_poll(now, None)
        return CycleReport(computed, published, pushed)

    def push(self, now: datetime) -> int:
        """Wake the devices if the user has updates no push has announced; how many were sent."""
        if self._pusher is None:
            return 0
        devices = self._devices.all()
        holdings = self._holdings.read()
        if not devices or not (holdings.holdings or holdings.watchlist):
            return 0
        last = self._state.last_push()
        if last is not None and now - last < PUSH_SPACING:
            return 0
        view = self._serving.view(now)
        try:
            found = responses.updates(view, holdings, now - UPDATES_LOOKBACK, UPDATES_LIMIT)
        finally:
            view.close()
        update_ids = [update.update_id for update in found.updates]
        announced = self._state.announced(update_ids)
        new = [update_id for update_id in update_ids if update_id not in announced]
        if not new:
            return 0
        tickets = self._pusher.send(devices, now)
        accepted = sum(ticket.ticket_id is not None for ticket in tickets)
        # Updates whose push Expo refused for every device go with the next push.
        announced_now = new if accepted else []
        records = [(t.push_token, t.ticket_id, t.error) for t in tickets]
        self._state.record_push(now, announced_now, records)
        for ticket in tickets:
            if ticket.error == NOT_REGISTERED:
                self._devices.remove(ticket.push_token)
        if accepted:
            log.info("woke %d devices for %d updates", accepted, len(new))
        else:
            errors = sorted({str(ticket.error) for ticket in tickets})
            log.warning("Expo refused every push: %s", "; ".join(errors))
        return accepted

    def check_receipts(self, now: datetime) -> None:
        """Record what became of the pushes sent a while ago, and forget devices gone."""
        if self._pusher is None:
            return
        waiting = self._state.awaiting_receipts(now - RECEIPT_DELAY)
        if not waiting:
            return
        receipts = self._pusher.receipts([push.ticket_id for push in waiting])
        for push in waiting:
            if push.ticket_id in receipts:
                error = receipts[push.ticket_id]
                self._state.record_receipt(push.push_id, "error" if error else "ok", error, now)
                if error == NOT_REGISTERED:
                    self._devices.remove(push.push_token)
            elif now - push.sent_at > RECEIPTS_KEPT:
                self._state.record_receipt(push.push_id, "error", "no receipt", now)

    def headlines_due(self, now: datetime) -> bool:
        return self._headlines_at is None or now - self._headlines_at >= HEADLINES_EVERY

    def refresh_headlines(self, now: datetime) -> None:
        """Fetch the headlines published since the last refresh and tell their companies; a
        failure, as while Alpaca is unavailable, waits for the next refresh."""
        self._headlines_at = now
        months = sorted({(now - HEADLINES_EVERY).strftime("%Y-%m"), now.strftime("%Y-%m")})
        runner = self.runner()
        try:
            runner.run("headlines", months, force=True)
            runner.run("company_headlines", months)
        except RunFailedError:
            log.warning("headlines refresh failed", exc_info=True)

    def refresh_calendars(self, runner: Runner, now: datetime) -> None:
        """Fetch the day's earnings dates with consensus, and the Implied moves of the week's
        releases; Context feeds, so a failure costs a day of them and nothing else."""
        today = eastern_today(now).isoformat()
        try:
            for step in ("earnings_dates", "option_moves"):
                runner.run(step, [today], force=True)
        except RunFailedError:
            log.warning("calendar refresh failed", exc_info=True)

    def nightly_due(self, now: datetime) -> bool:
        eastern = now.astimezone(edgar.EASTERN)
        in_window = NIGHTLY_AT <= eastern.time() < NIGHTLY_BY
        return in_window and self._state.nightly_on() != eastern.date()

    def nightly(self, now: datetime) -> None:
        """Fetch the last session's daily bars, rebuild the price tables and publish."""
        log.info("nightly: prices and the tables built on them")
        runner = self.runner()
        runner.run("daily_bars", force=True)
        runner.run("corporate_actions", [str(eastern_today(now).year)], force=True)
        # After the actions, whose new symbols it queries: the bars that date ticker changes.
        runner.run("symbol_bars", force=True)
        for step in NIGHTLY_STEPS:
            runner.run(step)
        self.refresh_calendars(runner, now)
        runner.run("event_filings")
        publish(runner.context.tables, self._settings.serving_path)
        self._state.record_nightly(now.astimezone(edgar.EASTERN).date())
