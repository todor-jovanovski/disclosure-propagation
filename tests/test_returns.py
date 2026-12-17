from datetime import date, timedelta
from typing import Any

import polars as pl
import pytest

from disprop.sources.alpaca import CORPORATE_ACTIONS_SCHEMA
from disprop.steps.returns import daily_returns

START = date(2024, 1, 1)
SESSIONS = pl.DataFrame({"session": [START + timedelta(days=day) for day in range(30)]})


def day(index: int) -> date:
    return START + timedelta(days=index)


def traded(security: str, closes: dict[int, float]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"security": security, "session": day(i), "close": close, "volume": 100}
            for i, close in closes.items()
        ],
        schema={"security": pl.String, "session": pl.Date, "close": pl.Float64, "volume": pl.Int64},
    )


def action(kind: str, symbol: str, when: date, **fields: Any) -> dict[str, Any]:
    row = dict.fromkeys(CORPORATE_ACTIONS_SCHEMA)
    row.update(id=f"{kind}-{symbol}-{when}", kind=kind, symbol=symbol, effective_date=when)
    row.update(fields)
    return row


def intervals(*rows: tuple[str, str, date, date | None]) -> pl.DataFrame:
    return pl.DataFrame(
        rows,
        schema={
            "security": pl.String,
            "symbol": pl.String,
            "valid_from": pl.Date,
            "valid_to": pl.Date,
        },
        orient="row",
    )


def returns_by_day(frame: pl.DataFrame, security: str) -> dict[date, float | None]:
    rows = frame.filter(pl.col("security") == security).select("session", "ret").rows()
    return dict(rows)


def test_returns_add_back_splits_and_dividends_and_span_gaps() -> None:
    bars = traded("s", {0: 100.0, 1: 102.0, 2: 51.5, 4: 50.0})
    actions = pl.DataFrame(
        [
            action("forward_split", "AAA", day(2), old_rate=1.0, new_rate=2.0),
            # Ex-date on a session without a trade: it counts toward the next trade.
            action("cash_dividend", "AAA", day(3), rate=1.0),
        ],
        schema=CORPORATE_ACTIONS_SCHEMA,
    )
    result = daily_returns(bars, intervals(("s", "AAA", day(0), None)), actions, SESSIONS)
    by_day = returns_by_day(result, "s")
    assert by_day[day(0)] is None
    assert by_day[day(1)] == pytest.approx(0.02)
    assert by_day[day(2)] == pytest.approx(51.5 * 2 / 102 - 1)
    assert by_day[day(4)] == pytest.approx((50 + 1) / 51.5 - 1)
    gaps = dict(result.select("session", "gap").rows())
    assert gaps[day(4)] == 1


def test_dividends_follow_the_security_that_held_the_symbol_then() -> None:
    # Cencora traded as ABC until day 10, then as COR; CoreSite held COR until day 8.
    bars = pl.concat(
        [traded("cencora", {4: 100.0, 5: 100.0, 12: 100.0}), traded("coresite", {4: 50.0, 5: 50.0})]
    )
    held = intervals(
        ("cencora", "ABC", day(0), day(10)),
        ("cencora", "COR", day(10), None),
        ("coresite", "COR", day(0), day(8)),
    )
    actions = pl.DataFrame(
        [action("cash_dividend", "COR", day(5), rate=1.0)], schema=CORPORATE_ACTIONS_SCHEMA
    )
    result = daily_returns(bars, held, actions, SESSIONS)
    assert returns_by_day(result, "cencora")[day(5)] == pytest.approx(0.0)
    assert returns_by_day(result, "coresite")[day(5)] == pytest.approx(0.02)
    symbols = dict(
        result.filter(pl.col("security") == "cencora").select("session", "symbol").rows()
    )
    assert (symbols[day(5)], symbols[day(12)]) == ("ABC", "COR")


def test_a_split_on_the_day_of_a_new_symbol_follows_the_security_listed_under_the_old() -> None:
    # Cryptyde traded as TYDE until day 3 and as OCTO from then, splitting 1-for-50 that day under
    # its old symbol.
    bars = traded("cryptyde", {2: 0.05, 3: 2.40})
    held = intervals(("cryptyde", "TYDE", day(0), day(3)), ("cryptyde", "OCTO", day(3), None))
    split = pl.DataFrame(
        [action("reverse_split", "TYDE", day(3), old_rate=50.0, new_rate=1.0)],
        schema=CORPORATE_ACTIONS_SCHEMA,
    )
    result = daily_returns(bars, held, split, SESSIONS)
    assert returns_by_day(result, "cryptyde")[day(3)] == pytest.approx(2.40 / 50 / 0.05 - 1)

    # Had another company taken TYDE that day, the split would be its own.
    bars = pl.concat([bars, traded("other", {2: 10.0, 3: 2.0})])
    held = pl.concat([held, intervals(("other", "TYDE", day(3), None))])
    result = daily_returns(bars, held, split, SESSIONS)
    assert returns_by_day(result, "cryptyde")[day(3)] == pytest.approx(2.40 / 0.05 - 1)
    assert returns_by_day(result, "other")[day(3)] == pytest.approx(2.0 / 50 / 10.0 - 1)


def test_spin_off_value_comes_from_the_new_shares_first_close() -> None:
    bars = pl.concat([traded("ge", {0: 84.0, 1: 66.0}), traded("gehc", {1: 57.0, 2: 58.0})])
    held = intervals(("ge", "GE", day(0), None), ("gehc", "GEHC", day(1), None))
    actions = pl.DataFrame(
        [
            action("spin_off", "GE", day(1), new_symbol="GEHC", old_rate=1.0, new_rate=1 / 3),
            action("spin_off", "GE", day(1), new_symbol="CVR", old_rate=1.0, new_rate=1.0)
            | {"id": "unpriced"},
        ],
        schema=CORPORATE_ACTIONS_SCHEMA,
    )
    priced_only = actions.filter(pl.col("id") != "unpriced")
    result = daily_returns(bars, held, priced_only, SESSIONS)
    assert returns_by_day(result, "ge")[day(1)] == pytest.approx((66 + 57 / 3) / 84 - 1)
    # A spin-off whose new shares have no price leaves the return unknown, not wrong.
    unknown = daily_returns(bars, held, actions, SESSIONS)
    assert returns_by_day(unknown, "ge")[day(1)] is None


def test_a_spike_reversed_the_next_session_is_marked_on_both_sessions() -> None:
    bars = traded("s", {0: 26.0, 1: 0.0072, 2: 26.1, 3: 26.5})
    result = daily_returns(
        bars,
        intervals(("s", "AAA", day(0), None)),
        pl.DataFrame(schema=CORPORATE_ACTIONS_SCHEMA),
        SESSIONS,
    )
    suspect = dict(result.select("session", "suspect").rows())
    assert suspect == {day(0): False, day(1): True, day(2): True, day(3): False}
