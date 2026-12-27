"""Alpaca's free market data: consolidated (SIP) daily bars, corporate actions, assets and news.

Alpaca resolves a symbol to its security as of the `asof` date, so one query covers a security's
whole history across ticker changes, labeled with the queried symbol. Bars are fetched raw, because
Alpaca applies dividend adjustments by ticker: a ticker that two securities used at different times
carries one security's dividends into the other's adjusted history (Cencora, queried as COR,
inherits CoreSite's dividends). Returns are computed from raw bars and each security's own
corporate actions instead. Without a paid plan SIP data is available up to 15 minutes ago, which
never matters for daily bars of past sessions. The trading API's asset list names every security
Alpaca knows, which tells an ETF or an exchange-traded note from a company's shares.

News comes from fiscal.ai since Alpaca dropped Benzinga in November 2026, taking Benzinga's whole
archive with it: the earliest article is of 29 April 2026, and each names one symbol, of any
market, without its exchange, published in batches at about :01 and :31 past the hour.
"""

from collections.abc import Iterator, Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Any

import orjson
import polars as pl

from disprop.http import HttpClient, RateLimit

DATA_HOST = "data.alpaca.markets"
# The trading API of a paper account, whose keys the free market data uses.
TRADING_HOST = "paper-api.alpaca.markets"
# About 180 requests a minute, under the free plan's 200, without bursts that draw 429s.
RATE_LIMITS = {
    DATA_HOST: RateLimit(requests=3, per_seconds=1.0),
    TRADING_HOST: RateLimit(requests=3, per_seconds=1.0),
}
BARS_URL = f"https://{DATA_HOST}/v2/stocks/bars"
CORPORATE_ACTIONS_URL = f"https://{DATA_HOST}/v1/corporate-actions"
NEWS_URL = f"https://{DATA_HOST}/v1beta1/news"
OPTIONS_URL = f"https://{DATA_HOST}/v1beta1/options/snapshots"
ASSETS_URL = f"https://{TRADING_HOST}/v2/assets"
MAX_BARS_LIMIT = 10_000
MAX_ACTIONS_LIMIT = 1_000
MAX_NEWS_LIMIT = 50
MAX_OPTIONS_LIMIT = 1_000
EASTERN = "America/New_York"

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

_RAW_BAR_SCHEMA: dict[str, pl.DataType] = {
    "t": pl.String(),
    "o": pl.Float64(),
    "h": pl.Float64(),
    "l": pl.Float64(),
    "c": pl.Float64(),
    "v": pl.Float64(),
    "n": pl.Float64(),
    "vw": pl.Float64(),
}

# One row per corporate action. `symbol` and `cusip` identify the security the action applies to
# (the payer, the splitting or spun-off-from security, the acquiree, or the renamed security);
# `new_symbol` and `new_cusip` the security it leads to (the renamed, spun-off or acquiring one).
# `rate` is cash per share; `old_rate` and `new_rate` are share ratios. `effective_date` is the
# ex-date, a merger's effective date, or a name change's process date. `details` keeps the
# provider's whole record.
CORPORATE_ACTIONS_SCHEMA: dict[str, pl.DataType] = {
    "id": pl.String(),
    "kind": pl.String(),
    "symbol": pl.String(),
    "cusip": pl.String(),
    "new_symbol": pl.String(),
    "new_cusip": pl.String(),
    "effective_date": pl.Date(),
    "rate": pl.Float64(),
    "old_rate": pl.Float64(),
    "new_rate": pl.Float64(),
    "special": pl.Boolean(),
    "details": pl.String(),
}


# One row per news article: `created_at`, when it was published, is its Knowledge time.
NEWS_SCHEMA: dict[str, pl.DataType] = {
    "id": pl.Int64(),
    "created_at": pl.Datetime("us", "UTC"),
    "updated_at": pl.Datetime("us", "UTC"),
    "headline": pl.String(),
    "summary": pl.String(),
    "url": pl.String(),
    "source": pl.String(),
    "symbols": pl.List(pl.String()),
}


# Every US equity security Alpaca knows, trading (`active`) or not (`inactive`).
ASSETS_SCHEMA: dict[str, pl.DataType] = {
    "id": pl.String(),
    "symbol": pl.String(),
    "name": pl.String(),
    "exchange": pl.String(),
    "status": pl.String(),
}


class AlpacaClient:
    def __init__(self, http: HttpClient, key_id: str, secret_key: str) -> None:
        self._http = http
        self._headers = {"APCA-API-KEY-ID": key_id, "APCA-API-SECRET-KEY": secret_key}

    def daily_bars(
        self, symbols: Sequence[str], start: date, end: date, asof: date | None
    ) -> pl.DataFrame:
        """Unadjusted daily bars, one row per queried symbol and session.

        Without `asof` Alpaca skips its symbol mapping and returns only the bars traded under each
        symbol itself, of whichever securities used it.
        """
        params = {
            "symbols": ",".join(symbols),
            "timeframe": "1Day",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "adjustment": "raw",
            "feed": "sip",
            "asof": asof.isoformat() if asof else "-",
            "limit": str(MAX_BARS_LIMIT),
        }
        frames = [
            _bars_frame(symbol, bars)
            for page in self._pages(BARS_URL, params)
            for symbol, bars in (page.get("bars") or {}).items()
            if bars
        ]
        if not frames:
            return pl.DataFrame(schema=DAILY_BARS_SCHEMA)
        return pl.concat(frames)

    def corporate_actions(self, start: date, end: date) -> pl.DataFrame:
        """Every corporate action of every security with an effective date in the range."""
        params = {
            "start": start.isoformat(),
            "end": end.isoformat(),
            "limit": str(MAX_ACTIONS_LIMIT),
        }
        rows = [
            action_row(kind, action)
            for page in self._pages(CORPORATE_ACTIONS_URL, params)
            for kind, actions in (page.get("corporate_actions") or {}).items()
            for action in actions
        ]
        return pl.DataFrame(rows, schema=CORPORATE_ACTIONS_SCHEMA)

    def news(self, start: datetime, end: datetime) -> pl.DataFrame:
        """Every news article published from `start` through `end`, oldest first."""
        params = {
            "start": _rfc3339(start),
            "end": _rfc3339(end),
            "limit": str(MAX_NEWS_LIMIT),
            "sort": "asc",
            "include_content": "false",
        }
        rows = [
            {
                "id": article["id"],
                "created_at": _instant(article["created_at"]),
                "updated_at": _instant(article["updated_at"]),
                "headline": article.get("headline") or "",
                "summary": article.get("summary") or None,
                "url": article.get("url") or None,
                "source": article.get("source") or None,
                "symbols": article.get("symbols") or [],
            }
            for page in self._pages(NEWS_URL, params)
            for article in page.get("news") or []
        ]
        return pl.DataFrame(rows, schema=NEWS_SCHEMA)

    def assets(self) -> pl.DataFrame:
        """Every US equity asset, active and inactive, with its name and listing exchange."""
        params = {"status": "all", "asset_class": "us_equity"}
        body = self._http.get(ASSETS_URL, params=params, headers=self._headers).json()
        return pl.DataFrame(
            [{column: asset.get(column) for column in ASSETS_SCHEMA} for asset in body],
            schema=ASSETS_SCHEMA,
        )

    def option_snapshots(
        self, symbol: str, expiries: tuple[date, date], strikes: tuple[float, float]
    ) -> dict[str, Any]:
        """The latest indicative quote of each option on a stock that expires and strikes within
        the ranges, by option symbol."""
        params = {
            "feed": "indicative",
            "limit": str(MAX_OPTIONS_LIMIT),
            "expiration_date_gte": expiries[0].isoformat(),
            "expiration_date_lte": expiries[1].isoformat(),
            "strike_price_gte": f"{strikes[0]:.2f}",
            "strike_price_lte": f"{strikes[1]:.2f}",
        }
        found: dict[str, Any] = {}
        for page in self._pages(f"{OPTIONS_URL}/{symbol}", params):
            found.update(page.get("snapshots") or {})
        return found

    def _pages(self, url: str, params: Mapping[str, str]) -> Iterator[dict[str, Any]]:
        while True:
            body = self._http.get(url, params=params, headers=self._headers).json()
            yield body
            token = body.get("next_page_token")
            if not token:
                return
            params = {**params, "page_token": token}


def _rfc3339(moment: datetime) -> str:
    """A moment as the API takes it: UTC to the second."""
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _instant(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC)


def _bars_frame(symbol: str, bars: list[dict[str, Any]]) -> pl.DataFrame:
    # Daily bars are stamped at midnight Eastern, so the session is the Eastern date; the price
    # steps check every session against the NYSE calendar in case the convention ever changes.
    return (
        pl.from_dicts(bars, schema=_RAW_BAR_SCHEMA, strict=False)
        .select(
            pl.lit(symbol).alias("symbol"),
            pl.col("t")
            .str.to_datetime("%Y-%m-%dT%H:%M:%SZ", time_zone="UTC")
            .dt.convert_time_zone(EASTERN)
            .dt.date()
            .alias("session"),
            pl.col("o").alias("open"),
            pl.col("h").alias("high"),
            pl.col("l").alias("low"),
            pl.col("c").alias("close"),
            pl.col("v").alias("volume"),
            pl.col("n").alias("trades"),
            pl.col("vw").alias("vwap"),
        )
        .cast(pl.Schema(DAILY_BARS_SCHEMA))
    )


def _first(action: Mapping[str, Any], *keys: str) -> Any:
    return next((action[key] for key in keys if action.get(key) not in (None, "")), None)


def action_row(kind: str, action: Mapping[str, Any]) -> dict[str, Any]:
    """Normalize one corporate action; `kind` is the provider's plural group name."""
    effective = _first(action, "ex_date", "effective_date", "process_date")
    return {
        "id": action.get("id"),
        "kind": kind.removesuffix("s"),
        "symbol": _first(action, "symbol", "source_symbol", "acquiree_symbol", "old_symbol"),
        "cusip": _first(action, "cusip", "source_cusip", "acquiree_cusip", "old_cusip"),
        "new_symbol": _first(action, "new_symbol", "acquirer_symbol"),
        "new_cusip": _first(action, "new_cusip", "acquirer_cusip"),
        "effective_date": date.fromisoformat(effective) if effective else None,
        "rate": _first(action, "rate", "cash_rate"),
        "old_rate": _first(action, "old_rate", "source_rate", "acquiree_rate"),
        "new_rate": _first(action, "new_rate", "acquirer_rate"),
        "special": action.get("special"),
        "details": orjson.dumps(action).decode(),
    }
