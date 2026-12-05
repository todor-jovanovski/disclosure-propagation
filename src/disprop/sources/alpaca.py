"""Alpaca's free market data: consolidated (SIP) daily bars, including stocks later delisted.

Alpaca resolves a symbol to its underlying company as of the `asof` date, so one query covers a
company's whole history across ticker changes, labeled with the queried symbol. Without a paid plan
SIP data is available up to 15 minutes ago, which never matters for daily bars of past sessions.
"""

from collections.abc import Iterator, Sequence
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

import polars as pl

from disprop.http import HttpClient, RateLimit

DATA_HOST = "data.alpaca.markets"
RATE_LIMITS = {DATA_HOST: RateLimit(requests=190, per_seconds=60.0)}
BARS_URL = f"https://{DATA_HOST}/v2/stocks/bars"
MAX_LIMIT = 10_000
EASTERN = ZoneInfo("America/New_York")

DAILY_BARS_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String(),
    "session": pl.Date(),
    "open": pl.Float64(),
    "high": pl.Float64(),
    "low": pl.Float64(),
    "close": pl.Float64(),
    "volume": pl.Int64(),
    "trades": pl.Int64(),
    "vwap": pl.Float64(),
}


class AlpacaClient:
    def __init__(self, http: HttpClient, key_id: str, secret_key: str) -> None:
        self._http = http
        self._headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret_key}

    def daily_bars(
        self, symbols: Sequence[str], start: date, end: date, asof: date
    ) -> pl.DataFrame:
        """Daily bars adjusted for splits and dividends, one row per symbol and session."""
        rows = (
            _bar_row(symbol, bar)
            for symbol, bars in self._pages(symbols, start, end, asof)
            for bar in bars
        )
        return pl.DataFrame(list(rows), schema=DAILY_BARS_SCHEMA)

    def _pages(
        self, symbols: Sequence[str], start: date, end: date, asof: date
    ) -> Iterator[tuple[str, list[dict[str, Any]]]]:
        params = {
            "symbols": ",".join(symbols),
            "timeframe": "1Day",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "adjustment": "all",
            "feed": "sip",
            "asof": asof.isoformat(),
            "limit": str(MAX_LIMIT),
        }
        while True:
            body = self._http.get(BARS_URL, params=params, headers=self._headers).json()
            yield from (body.get("bars") or {}).items()
            token = body.get("next_page_token")
            if not token:
                return
            params = {**params, "page_token": token}


def _bar_row(symbol: str, bar: dict[str, Any]) -> dict[str, Any]:
    # Daily bars are stamped at midnight Eastern, so the session is the Eastern date; the price
    # step checks every session against the NYSE calendar in case the convention ever changes.
    stamp = datetime.fromisoformat(bar["t"].replace("Z", "+00:00"))
    return {
        "symbol": symbol,
        "session": stamp.astimezone(EASTERN).date(),
        "open": bar["o"],
        "high": bar["h"],
        "low": bar["l"],
        "close": bar["c"],
        "volume": bar["v"],
        "trades": bar.get("n"),
        "vwap": bar.get("vw"),
    }
