"""Upcoming earnings dates with consensus estimates from the free tiers of Finnhub and Alpha
Vantage (ADR-0003, ADR-0019): Context feeds, shown in the app and never a model input.

Finnhub gives EPS and revenue estimates and the time of day; its free plan answers 60 requests a
minute and caps a calendar response, so it is asked a few days at a time. Alpha Vantage lists every
date of the coming quarter in one request, with EPS alone, and its free plan answers 25 requests a
day. Where both know a release, Finnhub's row is used. Neither is asked without its key.
"""

import csv
import io
from datetime import date, timedelta
from typing import Any

import polars as pl

from disprop.http import HttpClient, RateLimit

FINNHUB_HOST = "finnhub.io"
ALPHA_VANTAGE_HOST = "www.alphavantage.co"
RATE_LIMITS = {
    FINNHUB_HOST: RateLimit(requests=1, per_seconds=1.0),
    ALPHA_VANTAGE_HOST: RateLimit(requests=1, per_seconds=2.0),
}
FINNHUB_URL = f"https://{FINNHUB_HOST}/api/v1/calendar/earnings"
ALPHA_VANTAGE_URL = f"https://{ALPHA_VANTAGE_HOST}/query"
# How far ahead dates are asked for, and how many days at a time from Finnhub.
AHEAD = timedelta(days=28)
SPAN = timedelta(days=3)
_HOURS = {"bmo": "before_open", "amc": "after_close", "dmh": "during_session"}
_TIMES = {"pre-market": "before_open", "post-market": "after_close"}

EARNINGS_DATES_SCHEMA: dict[str, pl.DataType] = {
    "symbol": pl.String(),
    "release_date": pl.Date(),
    # before_open, during_session or after_close, where the feed says.
    "time_of_day": pl.String(),
    "fiscal_end": pl.Date(),
    "eps_estimate": pl.Float64(),
    # In US dollars.
    "revenue_estimate": pl.Float64(),
    "feed": pl.String(),
}


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def finnhub_rows(body: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "symbol": row["symbol"],
            "release_date": date.fromisoformat(row["date"]),
            "time_of_day": _HOURS.get(row.get("hour") or ""),
            "fiscal_end": None,
            "eps_estimate": _number(row.get("epsEstimate")),
            "revenue_estimate": _number(row.get("revenueEstimate")),
            "feed": "finnhub",
        }
        for row in body.get("earningsCalendar") or []
        if row.get("symbol") and row.get("date")
    ]


def alpha_vantage_rows(text: str) -> list[dict[str, Any]]:
    """The rows of its CSV; a refusal comes as JSON instead, which is an error."""
    if text.lstrip().startswith("{"):
        raise RuntimeError(f"Alpha Vantage refused the calendar: {text[:200]}")
    return [
        {
            "symbol": row["symbol"],
            "release_date": date.fromisoformat(row["reportDate"]),
            "time_of_day": _TIMES.get(row.get("timeOfTheDay") or ""),
            "fiscal_end": date.fromisoformat(row["fiscalDateEnding"])
            if row.get("fiscalDateEnding")
            else None,
            # The estimate is in the company's reporting currency.
            "eps_estimate": _number(row.get("estimate")) if row.get("currency") == "USD" else None,
            "revenue_estimate": None,
            "feed": "alpha_vantage",
        }
        for row in csv.DictReader(io.StringIO(text))
    ]


def earnings_dates(
    http: HttpClient, today: date, finnhub_key: str | None, alpha_vantage_key: str | None
) -> pl.DataFrame:
    """The releases expected from `today` through `AHEAD`, one row per symbol and date."""
    rows: list[dict[str, Any]] = []
    last = today + AHEAD
    if finnhub_key:
        start = today
        while start <= last:
            end = min(start + SPAN - timedelta(days=1), last)
            params = {"from": start.isoformat(), "to": end.isoformat()}
            # The key goes in a header, so that no error message carries it.
            found = http.get(FINNHUB_URL, params=params, headers={"X-Finnhub-Token": finnhub_key})
            rows += finnhub_rows(found.json())
            start = end + timedelta(days=1)
    if alpha_vantage_key:
        params = {
            "function": "EARNINGS_CALENDAR",
            "horizon": "3month",
            "apikey": alpha_vantage_key,
        }
        rows += alpha_vantage_rows(http.get(ALPHA_VANTAGE_URL, params=params).text)
    frame = pl.DataFrame(rows, schema=EARNINGS_DATES_SCHEMA)
    return (
        frame.filter(pl.col("release_date").is_between(today, last))
        .with_columns((pl.col("feed") == "finnhub").alias("_first"))
        .sort("symbol", "release_date", "_first", descending=[False, False, True])
        # The feeds can differ by a day on one release.
        .filter(
            (pl.col("release_date") - pl.col("release_date").shift(1).over("symbol"))
            .dt.total_days()
            .fill_null(99)
            > 7
        )
        .select(EARNINGS_DATES_SCHEMA.keys())
    )
