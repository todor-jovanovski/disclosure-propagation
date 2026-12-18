from datetime import date, timedelta
from typing import Any

import polars as pl
import pytest

from disprop.sources.alpaca import CORPORATE_ACTIONS_SCHEMA
from disprop.splits import restated_ratios
from disprop.steps.returns import daily_returns

START = date(2024, 1, 1)
SESSIONS = pl.DataFrame({"session": [START + timedelta(days=day) for day in range(120)]})
RESTATED_SCHEMA = {
    "cik": pl.Int64,
    "concept": pl.String,
    "factor": pl.Float64,
    "after": pl.Date,
    "before": pl.Date,
}


def day(index: int) -> date:
    return START + timedelta(days=index)


def traded(
    security: str,
    closes: dict[int, float],
    opens: dict[int, float] | None = None,
    volumes: dict[int, int] | None = None,
) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "security": security,
                "session": day(i),
                "open": (opens or {}).get(i, close),
                "close": close,
                "volume": (volumes or {}).get(i, 100),
            }
            for i, close in closes.items()
        ],
        schema={
            "security": pl.String,
            "session": pl.Date,
            "open": pl.Float64,
            "close": pl.Float64,
            "volume": pl.Int64,
        },
    )


def action(kind: str, symbol: str, when: date, **fields: Any) -> dict[str, Any]:
    row = dict.fromkeys(CORPORATE_ACTIONS_SCHEMA)
    row.update(id=f"{kind}-{symbol}-{when}", kind=kind, symbol=symbol, effective_date=when)
    row.update(fields)
    return row


def actions(*rows: dict[str, Any]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=CORPORATE_ACTIONS_SCHEMA)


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


def returns(
    bars: pl.DataFrame,
    held: pl.DataFrame,
    records: pl.DataFrame,
    restated: pl.DataFrame | None = None,
    owned: pl.DataFrame | None = None,
    blank_checks: tuple[int, ...] = (),
) -> pl.DataFrame:
    return daily_returns(
        bars,
        held,
        records,
        SESSIONS,
        pl.DataFrame(schema=RESTATED_SCHEMA) if restated is None else restated,
        pl.DataFrame(schema={"cik": pl.Int64, "security": pl.String}) if owned is None else owned,
        pl.DataFrame({"cik": list(blank_checks)}, schema={"cik": pl.Int64}),
    )


def returns_by_day(frame: pl.DataFrame, security: str) -> dict[date, float | None]:
    rows = frame.filter(pl.col("security") == security).select("session", "ret").rows()
    return dict(rows)


def steady(first: int, last: int, price: float) -> dict[int, float]:
    return dict.fromkeys(range(first, last), price)


def test_returns_add_back_splits_and_dividends_and_span_gaps() -> None:
    bars = traded("s", {0: 100.0, 1: 102.0, 2: 51.5, 4: 50.0})
    records = actions(
        action("forward_split", "AAA", day(2), old_rate=1.0, new_rate=2.0),
        # Ex-date on a session without a trade: it counts toward the next trade.
        action("cash_dividend", "AAA", day(3), rate=1.0),
    )
    result = returns(bars, intervals(("s", "AAA", day(0), None)), records)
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
    result = returns(bars, held, actions(action("cash_dividend", "COR", day(5), rate=1.0)))
    assert returns_by_day(result, "cencora")[day(5)] == pytest.approx(0.0)
    assert returns_by_day(result, "coresite")[day(5)] == pytest.approx(0.02)
    symbols = dict(
        result.filter(pl.col("security") == "cencora").select("session", "symbol").rows()
    )
    assert (symbols[day(5)], symbols[day(12)]) == ("ABC", "COR")


def test_a_split_on_the_day_of_a_new_symbol_goes_to_the_security_whose_price_it_explains() -> None:
    # Cryptyde traded as TYDE until day 3 and as OCTO from then, splitting 1-for-50 that day under
    # its old symbol.
    bars = traded("cryptyde", {2: 0.05, 3: 2.40})
    held = intervals(("cryptyde", "TYDE", day(0), day(3)), ("cryptyde", "OCTO", day(3), None))
    split = actions(action("reverse_split", "TYDE", day(3), old_rate=50.0, new_rate=1.0))
    assert returns_by_day(returns(bars, held, split), "cryptyde")[day(3)] == pytest.approx(
        2.40 / 50 / 0.05 - 1
    )
    # Another company that took TYDE that day comes first, but only where its price confirms it.
    other = pl.concat([bars, traded("other", {2: 10.0, 3: 10.2})])
    taken = pl.concat([held, intervals(("other", "TYDE", day(3), None))])
    result = returns(other, taken, split)
    assert returns_by_day(result, "cryptyde")[day(3)] == pytest.approx(2.40 / 50 / 0.05 - 1)
    assert returns_by_day(result, "other")[day(3)] == pytest.approx(0.02)
    confirmed = returns(pl.concat([bars, traded("other", {2: 10.0, 3: 480.0})]), taken, split)
    assert returns_by_day(confirmed, "other")[day(3)] == pytest.approx(480.0 / 50 / 10.0 - 1)
    assert returns_by_day(confirmed, "cryptyde")[day(3)] == pytest.approx(2.40 / 0.05 - 1)


def test_a_record_the_price_does_not_show_changes_nothing() -> None:
    # New Senior's 1-for-4 "reverse split" of 15 November 2018, while the price stayed put.
    bars = traded("snr", {0: 5.35, 1: 5.22, 2: 5.23})
    split = actions(action("reverse_split", "SNR", day(1), old_rate=4.0, new_rate=1.0))
    result = returns(bars, intervals(("snr", "SNR", day(0), None)), split)
    assert returns_by_day(result, "snr")[day(1)] == pytest.approx(5.22 / 5.35 - 1)


def test_a_split_applies_on_the_session_the_price_moved_near_its_date() -> None:
    # AI Financial's 1-for-20, listed for the 19th and effective two sessions later; one record
    # listed twice, and the same split recorded again as a stock merger on the day it took effect.
    bars = traded("aifu", {0: 0.17, 1: 0.17, 2: 0.18, 3: 3.30, 4: 3.20})
    held = intervals(("aifu", "AIFU", day(0), None))
    split = action("reverse_split", "AIFU", day(1), old_rate=20.0, new_rate=1.0)
    records = actions(
        split,
        split | {"id": "again"},
        action("stock_merger", "AIFU", day(3), new_symbol="AIFU", old_rate=1.0, new_rate=0.05),
    )
    by_day = returns_by_day(returns(bars, held, records), "aifu")
    assert by_day[day(1)] == pytest.approx(0.0)
    assert by_day[day(3)] == pytest.approx(3.30 / 20 / 0.18 - 1)


def test_a_stock_split_paid_as_a_dividend_counts_once() -> None:
    bars = traded("s", {0: 30.0, 1: 20.2})
    records = actions(
        action("forward_split", "AAA", day(1), old_rate=2.0, new_rate=3.0),
        action("stock_dividend", "AAA", day(1), rate=1.5),
    )
    result = returns(bars, intervals(("s", "AAA", day(0), None)), records)
    assert returns_by_day(result, "s")[day(1)] == pytest.approx(20.2 * 1.5 / 30.0 - 1)


def test_a_spin_off_recorded_as_a_reverse_split_leaves_the_return_unknown() -> None:
    # Spirit Realty's SMTA, one share per ten, recorded as a reverse split into 0.1 shares.
    bars = traded("src", {0: 8.76, 1: 7.64, 2: 7.66})
    record = actions(action("reverse_split", "SRC", day(1), old_rate=1.0, new_rate=0.1))
    by_day = returns_by_day(returns(bars, intervals(("src", "SRC", day(0), None)), record), "src")
    assert by_day[day(1)] is None
    assert by_day[day(2)] == pytest.approx(7.66 / 7.64 - 1)
    # Where the price does fall to a tenth, it is a consolidation.
    bars = traded("src", {0: 8.76, 1: 87.0})
    by_day = returns_by_day(returns(bars, intervals(("src", "SRC", day(0), None)), record), "src")
    assert by_day[day(1)] == pytest.approx(87.0 * 0.1 / 8.76 - 1)


def test_a_split_listed_under_a_later_symbol_goes_to_the_security_whose_price_it_explains() -> None:
    # Bonanza Creek's exchange of shares out of bankruptcy in 2017, listed under CIVI, its symbol
    # from 2021.
    bars = traded("bcei", {0: 0.505, 1: 39.2, 2: 38.0})
    held = intervals(("bcei", "BCEI", day(0), day(60)), ("bcei", "CIVI", day(60), None))
    record = actions(action("reverse_split", "CIVI", day(1), old_rate=111588.0, new_rate=1000.0))
    by_day = returns_by_day(returns(bars, held, record), "bcei")
    assert by_day[day(1)] == pytest.approx(39.2 * 1000 / 111588 / 0.505 - 1)


def test_securities_carrying_the_same_trades_both_split() -> None:
    # Pagaya's trades, found as PGY and as its blank check's EJFA.
    closes = {0: 0.9, 1: 11.0}
    bars = pl.concat([traded("pgy", closes), traded("ejfa", closes)])
    held = intervals(("pgy", "PGY", day(0), None), ("ejfa", "PGY", day(0), None))
    record = actions(action("reverse_split", "PGY", day(1), old_rate=12.0, new_rate=1.0))
    result = returns(bars, held, record)
    for security in ("pgy", "ejfa"):
        assert returns_by_day(result, security)[day(1)] == pytest.approx(11.0 / 12 / 0.9 - 1)


def test_a_merger_record_must_show_in_the_price() -> None:
    # The acquiree's last session under a share-for-share merger into another company.
    bars = traded("target", {0: 20.0, 1: 20.1})
    record = actions(
        action("stock_merger", "TGT", day(1), new_symbol="ACQ", old_rate=1.0, new_rate=0.9)
    )
    by_day = returns_by_day(
        returns(bars, intervals(("target", "TGT", day(0), None)), record), "target"
    )
    assert by_day[day(1)] == pytest.approx(0.005)


def restated(cik: int, concept: str, factor: float, after: int, before: int) -> dict[str, Any]:
    return {
        "cik": cik,
        "concept": concept,
        "factor": factor,
        "after": day(after),
        "before": day(before),
    }


def test_a_split_alpaca_never_lists_comes_from_restated_facts() -> None:
    # A 1-for-10 reverse split on day 30 that two later filings restate.
    closes = {**steady(0, 30, 0.5), **steady(30, 60, 5.2)}
    bars = traded("s", closes)
    held = intervals(("s", "AAA", day(0), None))
    owned = pl.DataFrame({"cik": [1], "security": ["s"]})
    facts = pl.DataFrame(
        [
            restated(1, "WeightedAverageNumberOfSharesOutstandingBasic", 0.1, 10, 50),
            restated(1, "EarningsPerShareBasic", 0.1, 10, 50),
        ],
        schema=RESTATED_SCHEMA,
    )
    result = returns(bars, held, actions(), facts, owned)
    assert returns_by_day(result, "s")[day(30)] == pytest.approx(5.2 / 10 / 0.5 - 1)
    # One fact alone, or facts of earnings per share alone, are not enough.
    for subset in (facts.head(1), facts.tail(1).vstack(facts.tail(1))):
        alone = returns(bars, held, actions(), subset, owned)
        assert returns_by_day(alone, "s")[day(30)] == pytest.approx(5.2 / 0.5 - 1)
    # A former blank check's merger restates the target's history by the exchange ratio.
    merged = returns(bars, held, actions(), facts, owned, blank_checks=(1,))
    assert returns_by_day(merged, "s")[day(30)] == pytest.approx(5.2 / 0.5 - 1)
    # A recorded change between the two filings is what they restate.
    recorded = actions(action("reverse_split", "AAA", day(40), old_rate=2.0, new_rate=1.0))
    covered = returns(traded("s", {**closes, **steady(40, 60, 10.4)}), held, recorded, facts, owned)
    assert returns_by_day(covered, "s")[day(30)] == pytest.approx(5.2 / 0.5 - 1)


def test_restated_ratios_round_to_a_split() -> None:
    facts = pl.DataFrame(
        {
            "cik": [1, 1, 1, 1, 1, 1, 1, 1],
            "concept": ["WeightedAverageNumberOfSharesOutstandingBasic"] * 2
            + ["EarningsPerShareBasic"] * 2
            + ["CommonStockSharesOutstanding"] * 2
            + ["WeightedAverageNumberOfDilutedSharesOutstanding"] * 2,
            "unit": ["shares"] * 2 + ["USD/shares"] * 2 + ["shares"] * 4,
            "period_start": [day(0)] * 8,
            "period_end": [day(9)] * 8,
            # Apple's 4-for-1 in weighted shares; earnings per share divided by 1.5 (3-for-2);
            # a count restated by 2.6 (no split); one restated by 1.1 (too small).
            "value": [4.617e9, 18.468e9, 3.0, 2.0, 100.0, 260.0, 100.0, 110.0],
            "accession": ["a", "b"] * 4,
            "filed": [day(10), day(50)] * 4,
        }
    )
    ratios = restated_ratios(facts).sort("concept")
    assert ratios.select("concept", "factor").rows() == [
        ("EarningsPerShareBasic", 1.5),
        ("WeightedAverageNumberOfSharesOutstandingBasic", 4.0),
    ]
    assert ratios.select("after", "before").unique().rows() == [(day(10), day(50))]


def test_a_spin_off_into_the_security_itself_is_no_distribution() -> None:
    # Genprex: a 1-for-50 reverse split, with the new CUSIP recorded as a spin-off into GNPX.
    bars = traded("gnpx", {0: 0.28, 1: 11.5})
    records = actions(
        action("reverse_split", "GNPX", day(1), old_rate=50.0, new_rate=1.0),
        action("spin_off", "GNPX", day(1), new_symbol="GNPX", old_rate=1.0, new_rate=1.0),
    )
    result = returns(bars, intervals(("gnpx", "GNPX", day(0), None)), records)
    assert returns_by_day(result, "gnpx")[day(1)] == pytest.approx(11.5 / 50 / 0.28 - 1)


def test_spin_off_value_comes_from_the_new_shares_first_close() -> None:
    bars = pl.concat([traded("ge", {0: 84.0, 1: 66.0}), traded("gehc", {1: 57.0, 2: 58.0})])
    held = intervals(("ge", "GE", day(0), None), ("gehc", "GEHC", day(1), None))
    records = actions(
        action("spin_off", "GE", day(1), new_symbol="GEHC", old_rate=1.0, new_rate=1 / 3),
        action("spin_off", "GE", day(1), new_symbol="CVR", old_rate=1.0, new_rate=1.0)
        | {"id": "unpriced"},
    )
    priced_only = records.filter(pl.col("id") != "unpriced")
    result = returns(bars, held, priced_only)
    assert returns_by_day(result, "ge")[day(1)] == pytest.approx((66 + 57 / 3) / 84 - 1)
    # A spin-off whose new shares have no price leaves the return unknown, not wrong.
    assert returns_by_day(returns(bars, held, records), "ge")[day(1)] is None


def suspect_days(bars: pl.DataFrame) -> set[date]:
    result = returns(bars, intervals(("s", "AAA", day(0), None)), actions())
    return set(result.filter("suspect").get_column("session"))


def test_a_spike_reversed_the_next_session_is_marked_on_both_sessions() -> None:
    assert suspect_days(traded("s", {0: 26.0, 1: 0.0072, 2: 26.1, 3: 26.5})) == {day(1), day(2)}


def test_a_thin_print_far_from_both_neighbours_is_marked_on_both_sessions() -> None:
    closes = {**steady(0, 20, 0.33), 20: 0.0001, 21: 0.23, 22: 0.24}
    bars = traded("s", closes, volumes={**dict.fromkeys(range(23), 30_000), 20: 900})
    assert suspect_days(bars) == {day(20), day(21)}
    # On the usual volume it is a move, however wild.
    assert suspect_days(traded("s", closes)) == set()


def test_a_price_that_jumps_as_the_volume_shrinks_marks_an_unrecorded_change_of_shares() -> None:
    # Seadrill's new shares out of bankruptcy under the old ticker: the price up 180 times, the
    # shares traded down to a fifteenth.
    closes = {**steady(0, 30, 0.10), **steady(30, 60, 18.5)}
    volumes = {**dict.fromkeys(range(30), 4_600_000), **dict.fromkeys(range(30, 60), 300_000)}
    assert suspect_days(traded("s", closes, volumes=volumes)) == {day(30)}
    # News that triples a price brings a burst of volume and keeps the shares trading.
    news = {
        **dict.fromkeys(range(30), 100_000),
        30: 5_000_000,
        **dict.fromkeys(range(31, 60), 300_000),
    }
    assert (
        suspect_days(traded("s", {**steady(0, 30, 1.0), **steady(30, 60, 3.0)}, volumes=news))
        == set()
    )
