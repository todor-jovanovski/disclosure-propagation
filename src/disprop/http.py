"""HTTP access with per-host rate limits, retries and streamed downloads."""

import fcntl
import hashlib
import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

import httpx

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class RateLimit:
    requests: int
    per_seconds: float


# A turn further ahead than this was taken before the clock was set back.
_FURTHEST = 3600.0


class _Schedule:
    """Gives each request to a host its turn, so that no span of `per_seconds` holds more than
    `requests`. Schedules kept in the same file share the limit, so that the live loops and a
    backfill, each its own process, stay within it together."""

    def __init__(
        self,
        limit: RateLimit,
        clock: Callable[[], float],
        sleep: Callable[[float], None],
        file: Path | None,
    ) -> None:
        self._limit = limit
        self._clock = clock
        self._sleep = sleep
        self._file = file
        self._turns: list[float] = []
        self._lock = threading.Lock()

    def acquire(self) -> None:
        """Take the next turn and wait for it."""
        with self._lock:
            if self._file is None:
                wait = self._take(self._turns)
            else:
                with self._file.open("a+") as file:
                    fcntl.flock(file, fcntl.LOCK_EX)
                    file.seek(0)
                    turns = [float(line) for line in file]
                    wait = self._take(turns)
                    file.seek(0)
                    file.truncate()
                    file.writelines(f"{turn!r}\n" for turn in turns)
        if wait > 0:
            self._sleep(wait)

    def _take(self, turns: list[float]) -> float:
        """Add the next turn to the latest ones; how long to wait for it."""
        now = self._clock()
        turns[:] = [turn for turn in turns if turn - now < _FURTHEST][-self._limit.requests :]
        full = len(turns) == self._limit.requests
        turn = max(now, turns[0] + self._limit.per_seconds) if full else now
        turns.append(turn)
        return turn - now


class HttpError(RuntimeError):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class HttpClient:
    """Requests that respect each host's rate limit and retry transient failures."""

    def __init__(
        self,
        *,
        user_agent: str,
        limits: Mapping[str, RateLimit],
        schedules: Path | None = None,
        transport: httpx.BaseTransport | None = None,
        max_retries: int = 8,
        timeout: float = 60.0,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        """`schedules` is a folder where processes that share the limits keep them."""
        self._client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept-Encoding": "gzip, deflate"},
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
        )
        if schedules is not None:
            schedules.mkdir(parents=True, exist_ok=True)
        self._schedules = {
            host: _Schedule(limit, clock, sleep, schedules / host if schedules else None)
            for host, limit in limits.items()
        }
        self._max_retries = max_retries
        self._sleep = sleep

    def close(self) -> None:
        self._client.close()

    def get(
        self,
        url: str,
        *,
        params: Mapping[str, str] | None = None,
        headers: Mapping[str, str] | None = None,
        retries: int | None = None,
    ) -> httpx.Response:
        """GET with retries; `retries` overrides the client's budget for this request."""

        def send() -> httpx.Response:
            return self._client.get(url, params=params, headers=headers)

        response = self._with_retries("GET", url, send, retries)
        response.read()
        return response

    def post_json(
        self, url: str, payload: object, *, headers: Mapping[str, str] | None = None
    ) -> httpx.Response:
        def send() -> httpx.Response:
            return self._client.post(url, json=payload, headers=headers)

        response = self._with_retries("POST", url, send)
        response.read()
        return response

    def download(self, url: str, destination: Path) -> tuple[str, int]:
        """Stream a response body to `destination`, returning its SHA-256 and size."""
        destination.parent.mkdir(parents=True, exist_ok=True)

        def send() -> httpx.Response:
            request = self._client.build_request("GET", url)
            return self._client.send(request, stream=True)

        response = self._with_retries("GET", url, send)
        digest = hashlib.sha256()
        size = 0
        try:
            with destination.open("wb") as file:
                for chunk in response.iter_bytes(chunk_size=1 << 20):
                    digest.update(chunk)
                    size += len(chunk)
                    file.write(chunk)
        finally:
            response.close()
        return digest.hexdigest(), size

    def _with_retries(
        self,
        method: str,
        url: str,
        send: Callable[[], httpx.Response],
        retries: int | None = None,
    ) -> httpx.Response:
        """Send within the host's rate limit, retrying transport errors, 429 and 5xx answers."""
        schedule = self._schedules.get(httpx.URL(url).host)
        max_retries = self._max_retries if retries is None else retries
        for attempt in range(max_retries + 1):
            if schedule is not None:
                schedule.acquire()
            try:
                response = send()
            except httpx.TransportError as error:
                if attempt == max_retries:
                    raise HttpError(f"{method} {url} failed: {error}") from error
                delay = _backoff(attempt)
                log.warning("%s failed (%s); retry %d in %.0fs", url, error, attempt + 1, delay)
                self._sleep(delay)
                continue
            if response.status_code in RETRYABLE_STATUS and attempt < max_retries:
                delay = _retry_after(response) or _backoff(attempt)
                status = response.status_code
                response.close()
                log.warning("%s answered %d; retry %d in %.0fs", url, status, attempt + 1, delay)
                self._sleep(delay)
                continue
            if response.is_error:
                response.read()
                response.close()
                status = response.status_code
                # The start of the body says why, as a language-model server's validation error.
                reason = " ".join(response.text[:300].split())
                raise HttpError(f"{method} {url} returned {status}: {reason}", status)
            return response
        raise HttpError(f"{method} {url} exhausted retries")


def _backoff(attempt: int) -> float:
    return min(60.0, 2.0**attempt)


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("Retry-After")
    if value is None:
        return None
    try:
        return float(value)
    except ValueError:
        return None
