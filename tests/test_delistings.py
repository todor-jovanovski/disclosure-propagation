from datetime import UTC, date, datetime

import polars as pl

from disprop.delistings import NASDAQ_FILER, final_returns

LAST = date(2022, 3, 4)
SESSIONS = [date(2022, 3, day) for day in (2, 3, 4)]


def _filed(cik: int, form: str, day: date, prefix: str = "0000876661", items: tuple = ()) -> dict:
    return {
        "cik": cik,
        "form": form,
        "accession": f"{prefix}-22-{cik:06d}",
        "accepted_at": datetime(day.year, day.month, day.day, 21, tzinfo=UTC),
        "items": list(items),
    }


def test_only_failures_take_a_replacement_return() -> None:
    closes = {1: 0.4, 2: 6.0, 3: 0.4, 4: 0.4, 5: 30.0, 6: 0.4}
    rows = [
        {"security": f"s{cik}", "session": session, "close": close}
        for cik, close in closes.items()
        for session in SESSIONS
    ]
    # The sixth still trades, so the data run past the others' last session.
    rows.append({"security": "s6", "session": date(2022, 3, 7), "close": 0.4})
    filings = [
        # Below the minimum bid, on Nasdaq; bankrupt, on NYSE; merged; without a notice.
        _filed(1, "25-NSE", date(2022, 3, 10), NASDAQ_FILER),
        _filed(2, "25-NSE", date(2022, 3, 10)),
        _filed(2, "8-K", date(2021, 11, 1), items=("1.03",)),
        _filed(3, "25-NSE", date(2022, 3, 10)),
        # An acquired firm above the minimum bid, without a merger's record.
        _filed(5, "25-NSE", date(2022, 3, 10)),
        _filed(6, "25-NSE", date(2022, 3, 10)),
    ]
    found = final_returns(
        pl.DataFrame(rows),
        pl.DataFrame({"cik": list(closes), "security": [f"s{cik}" for cik in closes]}),
        pl.DataFrame({"security": [f"s{cik}" for cik in closes], "symbol": list("ABCDEF")}),
        pl.DataFrame(filings, schema_overrides={"items": pl.List(pl.String)}),
        pl.DataFrame({"kind": ["cash_merger"], "symbol": ["C"], "effective_date": [LAST]}),
        pl.DataFrame(
            {"cik": [1], "exchange": ["NYSE"], "last_seen": [datetime(2022, 1, 1, tzinfo=UTC)]}
        ),
    )
    kept = found.select("security", "reason", "exchange", "final_return").rows()
    assert kept == [
        ("s1", "minimum_bid", "Nasdaq", -0.55),
        ("s2", "bankruptcy", "NYSE", -0.30),
    ]
