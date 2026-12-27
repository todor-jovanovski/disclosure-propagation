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
# delisted and trades again in July; the store holds no trades of the fourth. The fifth trades
# throughout, the sixth is bankrupt and never deregisters, and the seventh is halted without a
# notice.
FILINGS = _notified(
    *((cik, form, day) for cik in (1, 2, 3, 4)
      for form, day in (("25-NSE", NOTICE), ("15-12B", CONFIRMED))),
    (6, "25-NSE", date(2022, 4, 4)),
)  # fmt: skip
TRADED = pl.concat(
    [
        _traded(1, START, date(2022, 3, 4)),
        _traded(2, START, WEEKDAYS[-1]),
        _traded(3, START, NOTICE),
        _traded(3, date(2022, 7, 1), WEEKDAYS[-1]),
        _traded(5, START, WEEKDAYS[-1]),
        _traded(6, START, date(2022, 3, 4)),
        _traded(7, START, date(2022, 3, 4)),
    ]
)


def _sessions_after(day: date, count: int) -> datetime:
    return _closes([one for one in WEEKDAYS if one > day][count - 1])


def test_a_company_is_delisted_once_its_shares_stop_trading_around_a_notice() -> None:
    found = delistings(FILINGS, TRADED, CALENDAR)
    last = date(2022, 3, 4)
    assert found.drop("notice").rows() == [
        (1, True, last, _closes(last), _sessions_after(last, 5), None),
        (3, True, NOTICE, _closes(NOTICE), _sessions_after(NOTICE, 5), _closes(date(2022, 7, 1))),
        (4, True, None, _closes(NOTICE), _closes(CONFIRMED), None),
        # Known with its notice, a month after its shares stopped.
        (6, False, last, _closes(last), _closes(date(2022, 4, 4)), None),
        (7, False, last, _closes(last), _sessions_after(last, 60), None),
    ]


def test_a_company_that_trades_on_after_its_notice_is_delisted_once_it_falls_silent() -> None:
    # The notice's effect comes ten days later, until when it trades.
    filings = _notified((1, "25", NOTICE))
    traded = pl.concat([_traded(1, START, CONFIRMED), _traded(5, START, WEEKDAYS[-1])])

    [row] = delistings(filings, traded, CALENDAR).rows(named=True)

    # Five sessions after Thursday 17 March.
    assert (row["last_session"], row["delisted_from"]) == (CONFIRMED, _closes(date(2022, 3, 24)))


def test_a_pause_in_trading_is_no_delisting() -> None:
    # Seven sessions without a trade, with a class of notes withdrawn after they ended.
    traded = pl.concat(
        [
            _traded(1, START, date(2022, 3, 4)),
            _traded(1, date(2022, 3, 16), WEEKDAYS[-1]),
        ]
    )
    assert delistings(_notified((1, "25", CONFIRMED)), traded, CALENDAR).is_empty()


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
            pl.when(pl.col("delisted_to") <= moment).then(pl.col("delisted_to")),
            # The deregistration can come later than the delisting is known.
            pl.when(day >= CONFIRMED).then("deregistered").otherwise(False).alias("deregistered"),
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
