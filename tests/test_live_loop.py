from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import orjson
import polars as pl
import pytest

from disprop.api.models import Device, Holdings, Position
from disprop.api.publish import publish
from disprop.api.settings import ApiSettings
from disprop.api.state import DeviceStore, HoldingsStore, LiveState
from disprop.http import HttpClient
from disprop.live import loop as live_loop
from disprop.live.loop import (
    PUSH_SPACING,
    RECEIPT_DELAY,
    CycleReport,
    LiveLoop,
    LoopRunningError,
    only_loop,
)
from disprop.live.push import NOT_REGISTERED, ExpoPush, Ticket, silent_message
from disprop.pipeline import RunFailedError, RunReport
from disprop.sources.alpaca import DAILY_BARS_SCHEMA
from disprop.steps.prices import (
    DAILY_BARS_TABLE_SCHEMA,
    FIRST_BAR_DATE,
    planned_fetches,
    planned_symbol_fetches,
)
from tests import serving_store
from tests.serving_store import BETA_EXIT_COSTS, at

IPHONE = Device(push_token="ExponentPushToken[iphone]", platform="ios")
PIXEL = Device(push_token="ExponentPushToken[pixel]", platform="android")
# The day after Beta's exit costs became known.
NOW = at(date(2022, 9, 15), 18)


def test_a_silent_push_carries_only_when_it_was_sent() -> None:
    sent = datetime(2026, 12, 16, 21, 5, tzinfo=UTC)
    data = {"kind": "updates", "sentAt": "2026-12-16T21:05:00+00:00"}
    assert silent_message(IPHONE, sent) == {
        "to": IPHONE.push_token,
        "contentAvailable": True,
        "priority": "normal",
        "data": data,
    }
    assert silent_message(PIXEL, sent) == {"to": PIXEL.push_token, "priority": "high", "data": data}


def expo(handler, token: str | None = "secret") -> ExpoPush:
    http = HttpClient(
        user_agent="t", limits={}, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    return ExpoPush(http, token)


def test_expo_answers_a_ticket_or_an_error_for_each_device() -> None:
    sent: list[tuple[str | None, list]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append((request.headers.get("Authorization"), orjson.loads(request.content)))
        answers = [
            {"status": "ok", "id": "ticket-1"},
            {"status": "error", "message": "gone", "details": {"error": NOT_REGISTERED}},
        ]
        return httpx.Response(200, content=orjson.dumps({"data": answers}))

    tickets = expo(handler).send([IPHONE, PIXEL], NOW)

    assert tickets == [
        Ticket(IPHONE.push_token, "ticket-1", None),
        Ticket(PIXEL.push_token, None, NOT_REGISTERED),
    ]
    [(authorization, messages)] = sent
    assert authorization == "Bearer secret"
    assert [message["to"] for message in messages] == [IPHONE.push_token, PIXEL.push_token]


def test_receipts_say_whether_a_push_reached_apple_or_google() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert orjson.loads(request.content) == {"ids": ["a", "b"]}
        receipts = {
            "a": {"status": "ok"},
            "b": {"status": "error", "message": "x", "details": {"error": NOT_REGISTERED}},
        }
        return httpx.Response(200, content=orjson.dumps({"data": receipts}))

    assert expo(handler, None).receipts(["a", "b"]) == {"a": None, "b": NOT_REGISTERED}


def test_devices_register_by_their_push_token(tmp_path: Path) -> None:
    devices = DeviceStore(tmp_path / "state.sqlite")
    devices.register(IPHONE, NOW)
    devices.register(PIXEL, NOW)
    devices.register(IPHONE, NOW + timedelta(days=1))

    assert devices.all() == [IPHONE, PIXEL]
    devices.remove(PIXEL.push_token)
    assert devices.all() == [IPHONE]


class FakePusher:
    def __init__(self) -> None:
        self.sent: list[datetime] = []
        self.refused: set[str] = set()
        self.refusal = NOT_REGISTERED
        self.receipts_answer: dict[str, str | None] = {}

    def send(self, devices: Sequence[Device], sent_at: datetime) -> list[Ticket]:
        self.sent.append(sent_at)
        return [
            Ticket(device.push_token, None, self.refusal)
            if device.push_token in self.refused
            else Ticket(device.push_token, f"{device.platform}-{len(self.sent)}", None)
            for device in devices
        ]

    def receipts(self, ticket_ids: Sequence[str]) -> dict[str, str | None]:
        return {key: value for key, value in self.receipts_answer.items() if key in ticket_ids}


@pytest.fixture(scope="module")
def published(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("live")
    target = root / "serving" / "disprop.duckdb"
    publish(serving_store.build(root / "tables"), target)
    return target


def make_loop(tmp_path: Path, published: Path, pusher: FakePusher) -> tuple[LiveLoop, Path]:
    settings = ApiSettings(data_dir=tmp_path)
    settings.serving_path.parent.mkdir(parents=True)
    settings.serving_path.symlink_to(published)
    HoldingsStore(settings.state_path).replace(
        Holdings(holdings=[Position(cik=2, shares=50)], watchlist=[])
    )
    return LiveLoop(settings, pusher), settings.state_path


def test_a_push_wakes_the_devices_once_for_updates_no_push_announced(
    tmp_path: Path, published: Path
) -> None:
    pusher = FakePusher()
    loop, state = make_loop(tmp_path, published, pusher)

    assert loop.push(NOW) == 0, "no device has registered"

    DeviceStore(state).register(IPHONE, NOW)
    assert loop.push(NOW) == 1
    assert LiveState(state).announced([BETA_EXIT_COSTS]) == {BETA_EXIT_COSTS}

    # Nothing new: no push, however long after.
    assert loop.push(NOW + PUSH_SPACING * 2) == 0
    assert pusher.sent == [NOW]


def test_pushes_go_at_least_the_spacing_apart(tmp_path: Path, published: Path) -> None:
    pusher = FakePusher()
    loop, state = make_loop(tmp_path, published, pusher)
    DeviceStore(state).register(IPHONE, NOW)
    LiveState(state).record_push(NOW - timedelta(minutes=5), [], [(IPHONE.push_token, "t0", None)])

    assert loop.push(NOW) == 0
    assert loop.push(NOW - timedelta(minutes=5) + PUSH_SPACING) == 1


def test_a_device_whose_token_no_longer_reaches_its_app_is_forgotten(
    tmp_path: Path, published: Path
) -> None:
    pusher = FakePusher()
    loop, state = make_loop(tmp_path, published, pusher)
    devices = DeviceStore(state)
    devices.register(IPHONE, NOW)
    devices.register(PIXEL, NOW)
    pusher.refused.add(PIXEL.push_token)

    assert loop.push(NOW) == 1
    assert devices.all() == [IPHONE]

    # A receipt can say so later, too.
    pusher.receipts_answer = {"ios-1": NOT_REGISTERED}
    loop.check_receipts(NOW + RECEIPT_DELAY / 2)
    assert devices.all() == [IPHONE], "receipts are asked for only after a while"
    loop.check_receipts(NOW + RECEIPT_DELAY * 2)
    assert devices.all() == []
    assert LiveState(state).awaiting_receipts(NOW + timedelta(days=2)) == []


def test_updates_whose_push_reached_no_device_go_with_the_next_push(
    tmp_path: Path, published: Path
) -> None:
    pusher = FakePusher()
    pusher.refusal = "InvalidCredentials"
    loop, state = make_loop(tmp_path, published, pusher)
    live = LiveState(state)
    live.record_poll(NOW, None)
    DeviceStore(state).register(IPHONE, NOW)
    pusher.refused.add(IPHONE.push_token)

    assert loop.push(NOW) == 0
    assert live.announced([BETA_EXIT_COSTS]) == set()
    status = live.status()
    assert status is not None
    assert (status.pushed_at, status.push_error) == (NOW, "InvalidCredentials")

    pusher.refused.clear()
    assert loop.push(NOW + PUSH_SPACING / 2) == 0, "a refused push counts for the spacing"
    assert loop.push(NOW + PUSH_SPACING) == 1
    assert live.announced([BETA_EXIT_COSTS]) == {BETA_EXIT_COSTS}
    status = live.status()
    assert status is not None
    assert status.push_error is None

    # A receipt can say that the push reached no device.
    pusher.receipts_answer = {"ios-2": "InvalidCredentials"}
    loop.check_receipts(NOW + PUSH_SPACING + RECEIPT_DELAY * 2)
    status = live.status()
    assert status is not None
    assert status.push_error == "InvalidCredentials"


def test_a_push_without_a_receipt_after_a_day_is_recorded_as_lost(
    tmp_path: Path, published: Path
) -> None:
    pusher = FakePusher()
    loop, state = make_loop(tmp_path, published, pusher)
    DeviceStore(state).register(IPHONE, NOW)
    loop.push(NOW)

    loop.check_receipts(NOW + RECEIPT_DELAY * 2)
    assert len(LiveState(state).awaiting_receipts(NOW + timedelta(days=2))) == 1
    loop.check_receipts(NOW + timedelta(days=2))
    assert LiveState(state).awaiting_receipts(NOW + timedelta(days=3)) == []


def test_the_live_status_reports_the_latest_poll_push_and_failure(tmp_path: Path) -> None:
    state = LiveState(tmp_path / "state.sqlite")
    assert state.status() is None

    state.record_poll(NOW, None)
    state.record_push(NOW, ["a"], [(IPHONE.push_token, "t", None)])
    state.record_poll(NOW + timedelta(minutes=1), "HttpError: 503")

    status = state.status()
    assert status is not None
    assert (status.polled_at, status.pushed_at, status.error, status.push_error) == (
        NOW,
        NOW,
        "HttpError: 503",
        None,
    )


def test_nightly_runs_once_a_night_after_the_last_sessions_bars_are_final(
    tmp_path: Path, published: Path
) -> None:
    loop, state = make_loop(tmp_path, published, FakePusher())
    # 00:30, 01:30 and 05:30 Eastern on 16 December 2026: a refresh starting after 05:00 could
    # still run when EDGAR opens at 06:00, so a night missed waits for the next.
    assert not loop.nightly_due(datetime(2026, 12, 16, 5, 30, tzinfo=UTC))
    assert loop.nightly_due(datetime(2026, 12, 16, 6, 30, tzinfo=UTC))
    assert not loop.nightly_due(datetime(2026, 12, 16, 10, 30, tzinfo=UTC))

    # Done for the day, also for a loop started again on the same state.
    LiveState(state).record_nightly(date(2026, 12, 16))
    restarted = LiveLoop(ApiSettings(data_dir=tmp_path), FakePusher())
    assert not restarted.nightly_due(datetime(2026, 12, 16, 7, tzinfo=UTC))
    assert restarted.nightly_due(datetime(2026, 12, 17, 6, 30, tzinfo=UTC))


class FakeRunner:
    """Runs no step: the live filings' digest is what the test sets, and the dates named fail."""

    def __init__(self, digest: dict[str, str], failing: set[str]) -> None:
        self.context = SimpleNamespace(tables=SimpleNamespace(digest=lambda _: digest["now"]))
        self.failing = failing
        self.ran: list[tuple[str, list[str]]] = []

    def run(
        self, name: str, partitions: Sequence[str] | None = None, *, force: bool = False
    ) -> RunReport:
        self.ran.append((name, list(partitions or [])))
        failed = {day: RuntimeError("EDGAR answered 503") for day in partitions or ()}
        failed = {day: error for day, error in failed.items() if day in self.failing}
        if failed:
            raise RunFailedError(name, failed)
        return RunReport(name, list(partitions or []), [])


def test_a_cycle_publishes_when_a_filing_joined_and_reports_the_dates_that_failed(
    tmp_path: Path, published: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pusher = FakePusher()
    loop, state = make_loop(tmp_path, published, pusher)
    DeviceStore(state).register(IPHONE, NOW)
    digest, failing = {"now": "a"}, set[str]()
    runners: list[FakeRunner] = []
    publishes: list[Path] = []

    def runner() -> FakeRunner:
        runners.append(FakeRunner(digest, failing))
        return runners[-1]

    yesterday, today, tomorrow = "2022-09-14", "2022-09-15", "2022-09-16"
    monkeypatch.setattr(loop, "runner", runner)
    monkeypatch.setattr(live_loop, "live_days", lambda *_: [yesterday, today, tomorrow])
    monkeypatch.setattr(live_loop, "open_days", lambda *_: [yesterday])
    monkeypatch.setattr(live_loop, "publish", lambda _, target: publishes.append(target))

    # The first cycle reads the open past dates too; one that fails holds up neither the others'
    # publish nor the push, and is reported after them.
    failing.add(yesterday)
    with pytest.raises(RunFailedError, match=yesterday):
        loop.cycle(NOW)
    every = [yesterday, today, tomorrow]
    assert runners[-1].ran == [
        ("feed_listings", every),
        ("live_filings", every),
        ("event_filings", []),
    ]
    assert len(publishes) == 1
    assert pusher.sent == [NOW]

    # The next cycle reads it again; nothing joined, so nothing is published.
    failing.clear()
    minute = timedelta(minutes=1)
    assert loop.cycle(NOW + minute) == CycleReport(computed=3, published=False, pushed=0)

    # Then the past dates wait for their next check.
    assert loop.cycle(NOW + 2 * minute) == CycleReport(computed=2, published=False, pushed=0)
    assert runners[-1].ran == [
        ("feed_listings", [today, tomorrow]),
        ("live_filings", [today, tomorrow]),
    ]

    digest["now"] = "b"
    assert loop.cycle(NOW + 3 * minute) == CycleReport(computed=2, published=True, pushed=0)
    assert len(publishes) == 2
    status = LiveState(state).status()
    assert status is not None
    assert status.polled_at == NOW + 3 * minute


def test_headlines_are_refreshed_every_half_hour_and_a_failure_waits_for_the_next(
    tmp_path: Path, published: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop, _ = make_loop(tmp_path, published, FakePusher())
    runners: list[FakeRunner] = []
    failing: set[str] = set()

    def runner() -> FakeRunner:
        runners.append(FakeRunner({"now": "a"}, failing))
        return runners[-1]

    monkeypatch.setattr(loop, "runner", runner)
    first = datetime(2026, 12, 1, 0, 10, tzinfo=UTC)

    assert loop.headlines_due(first)
    loop.refresh_headlines(first)

    # Just after a month begins, the last half hour of the month before is fetched too.
    months = ["2026-11", "2026-12"]
    assert runners[-1].ran == [("headlines", months), ("company_headlines", months)]
    assert not loop.headlines_due(first + timedelta(minutes=29))
    failing.add("2026-12")
    later = first + timedelta(minutes=30)
    assert loop.headlines_due(later)
    loop.refresh_headlines(later)
    assert runners[-1].ran == [("headlines", ["2026-12"])]
    assert not loop.headlines_due(later + timedelta(minutes=1))


def test_the_cycle_after_a_nightly_refresh_reads_the_clock_again(
    tmp_path: Path, published: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    loop, _ = make_loop(tmp_path, published, FakePusher())
    refreshed = NOW + timedelta(minutes=31)
    moments = iter([NOW, refreshed])

    class Clock(datetime):
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return next(moments)

    cycled: list[datetime] = []
    monkeypatch.setattr(live_loop, "datetime", Clock)
    monkeypatch.setattr(loop, "nightly_due", lambda now: True)
    monkeypatch.setattr(loop, "nightly", lambda now: None)
    monkeypatch.setattr(loop, "cycle", lambda now: cycled.append(now) or CycleReport(0, False, 0))

    loop.run(cycles=1)

    assert cycled == [refreshed]


def test_a_second_loop_on_the_same_store_refuses_to_start(tmp_path: Path, published: Path) -> None:
    loop, state = make_loop(tmp_path, published, FakePusher())

    with only_loop(state.with_name("live.lock")), pytest.raises(LoopRunningError):
        loop.run(cycles=1)


def test_a_nightly_fetch_asks_only_for_the_sessions_after_each_querys_latest_bar() -> None:
    end = date(2026, 12, 15)
    listed = date(2026, 12, 5)
    queries = pl.DataFrame(
        {
            "symbol": ["AAPL", "ATVI", "ABNB", "AMD"],
            "asof": [listed, date(2023, 10, 13), listed, listed],
        }
    )
    bar = {
        "open": 1.0,
        "high": 1.0,
        "low": 1.0,
        "close": 1.0,
        "volume": 1,
        "trades": 1,
        "vwap": 1.0,
    }
    previous = pl.DataFrame(
        [
            {"asof": listed, "symbol": "AAPL", "session": date(2026, 12, 11), **bar},
            {"asof": date(2023, 10, 13), "symbol": "ATVI", "session": date(2023, 10, 12), **bar},
            {"asof": listed, "symbol": "AMD", "session": end, **bar},
        ],
        schema=DAILY_BARS_TABLE_SCHEMA,
    )

    planned = planned_fetches(queries, previous, end)

    # Apple from the day after its latest bar; Activision stopped trading; Airbnb was never
    # fetched; AMD is current.
    assert planned.sort("symbol").rows() == [
        (listed, "AAPL", date(2026, 12, 12)),
        (listed, "ABNB", FIRST_BAR_DATE),
    ]


def test_a_nightly_fetch_of_symbols_own_bars_starts_after_the_partitions_latest_session() -> None:
    end = date(2026, 12, 15)
    bar = {
        "open": 1.0,
        "high": 1.0,
        "low": 1.0,
        "close": 1.0,
        "volume": 1,
        "trades": 1,
        "vwap": 1.0,
    }
    previous = pl.DataFrame(
        [
            {"symbol": "AAPL", "session": date(2026, 12, 11), **bar},
            {"symbol": "ATVI", "session": date(2023, 10, 12), **bar},
        ],
        schema=DAILY_BARS_SCHEMA,
    )

    planned = planned_symbol_fetches(["AAPL", "ABNB", "ATVI"], previous, end)

    # Activision's symbol is asked again from the partition's latest session, since another
    # security can take it up; Airbnb has no bars yet.
    assert planned == [(FIRST_BAR_DATE, ["ABNB"]), (date(2026, 12, 12), ["AAPL", "ATVI"])]
    assert planned_symbol_fetches(["ABNB"], previous.clear(), end) == [(FIRST_BAR_DATE, ["ABNB"])]
