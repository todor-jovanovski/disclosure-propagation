from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop.delistings import NASDAQ_FILER, delistings, final_returns
from disprop.steps.coverage import delisting_coverage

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


WEEKDAYS = [
    day
    for day in (date(2022, 1, 3) + timedelta(days=offset) for offset in range(250))
    if day.weekday() < 5
]


def _closes(day: date) -> datetime:
    return datetime(day.year, day.month, day.day, 21, tzinfo=UTC)


CALENDAR = pl.DataFrame({"session": WEEKDAYS, "close_at": [_closes(day) for day in WEEKDAYS]})


def _notified(*rows: tuple[int, str, date]) -> pl.DataFrame:
    return pl.DataFrame([_filed(*row) for row in rows]).select("cik", "form", "accepted_at")


def _traded(cik: int, first: date, last: date) -> pl.DataFrame:
    days = [day for day in WEEKDAYS if first <= day <= last]
    return pl.DataFrame({"cik": [cik] * len(days), "session": days})


START, NOTICE, CONFIRMED = date(2022, 1, 3), date(2022, 3, 7), date(2022, 3, 17)
# The first firm is acquired; the second retires a class of notes and trades on; the third is
# delisted and trades again in July; the store holds no trades of the fourth.
FILINGS = _notified(
    *((cik, form, day) for cik in (1, 2, 3, 4)
      for form, day in (("25-NSE", NOTICE), ("15-12B", CONFIRMED))),
)  # fmt: skip
TRADED = pl.concat(
    [
        _traded(1, START, date(2022, 3, 4)),
        _traded(2, START, WEEKDAYS[-1]),
        _traded(3, START, NOTICE),
        _traded(3, date(2022, 7, 1), WEEKDAYS[-1]),
        _traded(5, START, WEEKDAYS[-1]),
    ]
)


def test_a_company_is_delisted_once_its_filings_are_in_and_its_shares_stop_trading() -> None:
    found = delistings(FILINGS, TRADED, CALENDAR)
    assert found.select("cik", "last_session", "ended_at", "delisted_from", "delisted_to").rows() \
        == [
        (1, date(2022, 3, 4), _closes(date(2022, 3, 4)), _closes(CONFIRMED), None),
        (3, NOTICE, _closes(NOTICE), _closes(CONFIRMED), _closes(date(2022, 7, 1))),
        (4, None, _closes(NOTICE), _closes(CONFIRMED), None),
    ]  # fmt: skip


def test_a_company_that_trades_on_after_its_deregistration_is_delisted_once_it_falls_silent() \
        -> None:  # fmt: skip
    # Deregistered with the notice, whose effect comes ten days later, until when it trades.
    filings = _notified((1, "25", NOTICE), (1, "15-12G", NOTICE))
    traded = pl.concat([_traded(1, START, CONFIRMED), _traded(5, START, WEEKDAYS[-1])])

    [row] = delistings(filings, traded, CALENDAR).rows(named=True)

    # Five sessions after Thursday 17 March.
    assert (row["last_session"], row["delisted_from"]) == (CONFIRMED, _closes(date(2022, 3, 24)))


def test_delistings_known_at_a_moment_are_those_found_from_what_was_known_then() -> None:
    full = delistings(FILINGS, TRADED, CALENDAR)
    for day in WEEKDAYS:
        moment = _closes(day)
        known = delistings(
            FILINGS.filter(pl.col("accepted_at") <= moment),
            TRADED.filter(pl.col("session") <= day),
            CALENDAR,
        )
        then = full.filter(pl.col("delisted_from") <= moment).with_columns(
            pl.when(pl.col("delisted_to") <= moment).then(pl.col("delisted_to"))
        )
        assert known.equals(then), day


def test_coverage_counts_operating_companies_that_were_delisted() -> None:
    found = delistings(FILINGS, TRADED, CALENDAR)
    history = pl.DataFrame(
        {
            "cik": [1, 3, 4],
            "known_at": [datetime(2015, 1, 1, tzinfo=UTC)] * 3,
            # The third is a blank check.
            "sic": ["3674", "6770", "2834"],
        }
    )
    assert delisting_coverage(found, history).rows() == [(2022, 2, 1, 0.5)]
