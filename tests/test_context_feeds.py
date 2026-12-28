from datetime import date
from typing import Any

import pytest

from disprop.implied_moves import implied_move, option_terms
from disprop.sources.calendars import alpha_vantage_rows, earnings_dates, finnhub_rows

TODAY = date(2026, 12, 28)
FINNHUB = {
    "earningsCalendar": [
        {"date": "2027-01-06", "epsActual": None, "epsEstimate": 1.5, "hour": "amc", "quarter": 4,
         "revenueActual": None, "revenueEstimate": 2.5e9, "symbol": "STZ", "year": 2026},
        {"date": "2027-01-07", "epsEstimate": None, "hour": "", "revenueEstimate": None,
         "symbol": "XYZ"},
        {"date": "", "symbol": "NONE"},
    ]
}  # fmt: skip
ALPHA_VANTAGE = (
    "symbol,name,reportDate,fiscalDateEnding,estimate,currency,timeOfTheDay\r\n"
    "STZ,CONSTELLATION,2027-01-07,2026-11-30,1.4,USD,post-market\r\n"
    "IBM,INTERNATIONAL BUSINESS MACHINES,2027-01-20,2026-12-31,4.63,USD,\r\n"
    "SAP,SAP SE,2027-01-21,2026-12-31,1.1,EUR,pre-market\r\n"
    "LATE,LATER INC,2027-03-20,2026-12-31,1,USD,\r\n"
)


class _Response:
    def __init__(self, body: Any) -> None:
        self.text, self._body = body if isinstance(body, str) else "", body

    def json(self) -> Any:
        return self._body


class _Http:
    """Answers each feed as it does, once with its rows, and records what it was asked."""

    def __init__(self) -> None:
        self.asked: list[tuple[str, dict[str, str], dict[str, str]]] = []

    def get(
        self, url: str, params: dict[str, str], headers: dict[str, str] | None = None
    ) -> _Response:
        self.asked.append((url, params, headers or {}))
        if "finnhub" not in url:
            return _Response(ALPHA_VANTAGE)
        in_span = params["from"] <= "2027-01-06" <= params["to"]
        return _Response(FINNHUB if in_span else {"earningsCalendar": []})


def test_both_feeds_join_with_finnhub_first() -> None:
    http = _Http()
    found = earnings_dates(http, TODAY, "secret", "other")  # type: ignore[arg-type]
    rows = {row["symbol"]: row for row in found.iter_rows(named=True)}
    # One release a day apart in the two feeds is one release; one past four weeks is not asked for.
    assert set(rows) == {"STZ", "XYZ", "IBM", "SAP"}
    assert rows["STZ"]["feed"] == "finnhub" and rows["STZ"]["release_date"] == date(2027, 1, 6)
    assert rows["STZ"]["revenue_estimate"] == 2.5e9 and rows["STZ"]["time_of_day"] == "after_close"
    assert rows["IBM"]["eps_estimate"] == 4.63 and rows["IBM"]["time_of_day"] is None
    # An estimate in euros is not one in dollars.
    assert rows["SAP"]["eps_estimate"] is None
    assert not any("secret" in str(params) for _, params, _ in http.asked)


def test_a_feed_without_its_key_is_not_asked() -> None:
    http = _Http()
    assert earnings_dates(http, TODAY, None, None).is_empty()  # type: ignore[arg-type]
    assert http.asked == []


def test_a_refusal_is_an_error_not_an_empty_calendar() -> None:
    with pytest.raises(RuntimeError, match="refused"):
        alpha_vantage_rows('{"Information": "25 requests per day"}')
    assert len(finnhub_rows(FINNHUB)) == 2


def _quote(bid: float, ask: float) -> dict[str, Any]:
    return {"latestQuote": {"bp": bid, "ap": ask}}


def test_the_implied_move_is_the_nearest_straddle_after_the_release() -> None:
    assert option_terms("AAPL261231C00255000") == (date(2026, 12, 31), "C", 255.0)
    assert option_terms("not an option") is None
    release = date(2026, 12, 30)
    snapshots = {
        # Expires on the release day, before a release after the close moves the stock.
        "ABC261230C00100000": _quote(1, 1.1),
        "ABC261230P00100000": _quote(1, 1.1),
        "ABC261231C00100000": _quote(2.9, 3.1),
        "ABC261231P00100000": _quote(1.9, 2.1),
        "ABC261231C00105000": _quote(1, 1.1),
        "ABC261231P00105000": _quote(5, 5.2),
        # A call without its put, and a quote too wide to mean anything.
        "ABC261231C00101000": _quote(2.5, 2.6),
        "ABC261231P00101000": _quote(0.1, 5),
        "ABC270115C00100000": _quote(6, 6.2),
        "ABC270115P00100000": _quote(5, 5.2),
    }
    assert implied_move(snapshots, 101.0, release) == (
        date(2026, 12, 31), 100.0, pytest.approx(5.0 / 101.0),
    )  # fmt: skip
    assert implied_move({}, 101.0, release) is None
