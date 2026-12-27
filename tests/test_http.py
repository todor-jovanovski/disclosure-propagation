import hashlib
from pathlib import Path

import httpx
import pytest

from disprop.http import HttpClient, HttpError, RateLimit


class FakeTime:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def client(handler, time: FakeTime, limits=None) -> HttpClient:
    return HttpClient(
        user_agent="Test test@example.com",
        limits=limits or {},
        transport=httpx.MockTransport(handler),
        clock=time.clock,
        sleep=time.sleep,
    )


def test_sends_user_agent_and_returns_body() -> None:
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["agent"] = request.headers["User-Agent"]
        return httpx.Response(200, text="ok")

    response = client(handler, FakeTime()).get("https://www.sec.gov/x")
    assert response.text == "ok"
    assert seen["agent"] == "Test test@example.com"


def test_rate_limit_spaces_requests_beyond_the_burst() -> None:
    time = FakeTime()
    http = client(
        lambda _: httpx.Response(200), time, {"www.sec.gov": RateLimit(requests=2, per_seconds=1)}
    )
    for _ in range(4):
        http.get("https://www.sec.gov/x")
    assert time.sleeps == pytest.approx([0.5, 0.5])


def test_clients_that_keep_their_schedules_together_share_the_limit(tmp_path: Path) -> None:
    """As the live loop and the forecast loop do, each in its own process."""
    time = FakeTime()
    limits = {"www.sec.gov": RateLimit(requests=2, per_seconds=1)}
    one, other = (
        HttpClient(
            user_agent="Test test@example.com",
            limits=limits,
            schedules=tmp_path / "limits",
            transport=httpx.MockTransport(lambda _: httpx.Response(200)),
            clock=time.clock,
            sleep=time.sleep,
        )
        for _ in range(2)
    )
    for client in (one, other, one, other):
        client.get("https://www.sec.gov/x")
    assert time.sleeps == pytest.approx([0.5, 0.5])

    # A schedule written before the clock was set back does not hold the next request up.
    (tmp_path / "limits" / "www.sec.gov").write_text(repr(time.now + 86_400))
    one.get("https://www.sec.gov/x")
    assert time.sleeps == pytest.approx([0.5, 0.5])


def test_retries_transient_failures_and_honours_retry_after() -> None:
    time = FakeTime()
    throttled = httpx.Response(429, headers={"Retry-After": "7"})
    responses = iter([httpx.Response(503), throttled, httpx.Response(200)])
    response = client(lambda _: next(responses), time).get("https://www.sec.gov/x")
    assert response.status_code == 200
    assert time.sleeps == [1.0, 7.0]


def test_client_errors_are_not_retried() -> None:
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(404)

    with pytest.raises(HttpError, match="404"):
        client(handler, FakeTime()).get("https://www.sec.gov/missing")
    assert len(calls) == 1


def test_download_streams_to_file_with_hash(tmp_path: Path) -> None:
    body = b"x" * 3_000_000
    destination = tmp_path / "out.bin"
    sha256, size = client(lambda _: httpx.Response(200, content=body), FakeTime()).download(
        "https://www.sec.gov/big", destination
    )
    assert destination.read_bytes() == body
    assert (sha256, size) == (hashlib.sha256(body).hexdigest(), len(body))
