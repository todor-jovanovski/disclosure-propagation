"""Implied moves (CONTEXT.md): how far option prices expect a stock to move over an Event.

The at-the-money straddle that expires first after the release costs about the mean absolute move
its buyers expect by then, so its price over the stock's is the Implied move. Quotes are Alpaca's
free indicative ones, so the number is context beside the ranges, never an input.
"""

import re
from collections.abc import Mapping
from datetime import date
from typing import Any

import polars as pl

IMPLIED_MOVES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "symbol": pl.String(),
    "release_date": pl.Date(),
    "expiry": pl.Date(),
    "strike": pl.Float64(),
    "price": pl.Float64(),
    # The straddle's price over the stock's.
    "implied_move": pl.Float64(),
    "known_at": pl.Datetime("us", "UTC"),
}
# An option symbol: root, expiry as YYMMDD, call or put, strike in thousandths.
_SYMBOL = re.compile(r"^[A-Z0-9.]+?(\d{6})([CP])(\d{8})$")
# A quote whose spread is wider than this share of its middle says little.
MAX_SPREAD = 0.5


def option_terms(symbol: str) -> tuple[date, str, float] | None:
    """An option's expiry, side (C or P) and strike."""
    found = _SYMBOL.match(symbol)
    if found is None:
        return None
    day, side, strike = found.groups()
    return date(2000 + int(day[:2]), int(day[2:4]), int(day[4:])), side, int(strike) / 1000


def _middle(snapshot: Mapping[str, Any]) -> float | None:
    quote = snapshot.get("latestQuote") or {}
    bid, ask = quote.get("bp") or 0.0, quote.get("ap") or 0.0
    if bid <= 0 or ask < bid:
        return None
    middle = (bid + ask) / 2
    return middle if ask - bid <= MAX_SPREAD * middle else None


def implied_move(
    snapshots: Mapping[str, Mapping[str, Any]], price: float, release: date
) -> tuple[date, float, float] | None:
    """The first expiry after the release that has a quoted straddle, its strike nearest the
    price, and the Implied move; None without one. A release after the close moves the next
    session, so an expiry on the release date does not count."""
    quoted: dict[tuple[date, float], dict[str, float]] = {}
    for symbol, snapshot in snapshots.items():
        terms, middle = option_terms(symbol), _middle(snapshot)
        if terms is not None and middle is not None and terms[0] > release:
            quoted.setdefault((terms[0], terms[2]), {})[terms[1]] = middle
    straddles = {key: sides["C"] + sides["P"] for key, sides in quoted.items() if len(sides) == 2}
    if not straddles or price <= 0:
        return None
    expiry = min(day for day, _ in straddles)
    strike = min((one for day, one in straddles if day == expiry), key=lambda s: abs(s - price))
    return expiry, strike, straddles[expiry, strike] / price
