from datetime import date, timedelta

import polars as pl

from disprop.histories import completed, repeats, series_keys, spells, unfound

START = date(2024, 1, 1)
SESSIONS = pl.DataFrame({"session": [START + timedelta(days=day) for day in range(200)]})


def day(index: int) -> date:
    return START + timedelta(days=index)


def history(symbol: str, asof: int, closes: list[float]) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": symbol,
            "asof": day(asof),
            "session": [day(i + 1) for i in range(len(closes))],
            "close": closes,
            "volume": [100 + i for i in range(len(closes))],
        }
    )


def test_histories_with_the_same_start_share_a_key() -> None:
    closes = [10.0, 11.0, 12.0, 11.5, 12.5, 13.0]
    frame = pl.concat(
        [
            history("FB", 0, closes),
            history("META", 5, closes),
            # The old ticker's history cut at a rename, and a longer history fetched a day later.
            history("OLD", 0, closes[:5]),
            history("META", 9, [*closes, 13.5]),
            history("OTHER", 0, [10.0, 11.0, 12.0, 11.5, 12.6, 13.0]),
        ]
    )
    keys = series_keys(frame.lazy())
    by_query = {(row["symbol"], row["asof"]): row["key"] for row in keys.iter_rows(named=True)}
    assert (
        len(
            {
                by_query[("FB", day(0))],
                by_query[("META", day(5))],
                by_query[("OLD", day(0))],
                by_query[("META", day(9))],
            }
        )
        == 1
    )
    assert by_query[("OTHER", day(0))] != by_query[("FB", day(0))]
    assert keys.filter(pl.col("symbol") == "OLD").get_column("bars").item() == 5


def test_histories_that_part_are_two_securities_and_the_second_starts_where_they_part() -> None:
    old = [10.0, 11.0, 12.0, 11.5, 12.5, 13.0]
    bars = pl.concat(
        [
            # Dow Chemical's shares, which became DowDuPont's and DuPont's.
            history("DD", 9, [*old, 13.5, 14.0, 14.5, 14.2, 14.8, 15.0]),
            # The symbol's next holder after a pause, behind the same start.
            pl.concat(
                [
                    history("DOW", 9, old),
                    history("DOW", 9, [0.0] * 8 + [50.0, 51.0, 52.0, 53.0]).tail(4),
                ]
            ),
            history("DWDP", 5, [*old, 13.5, 14.0]),
            # The same listing by itself, as a query of another date returns it.
            history("DOW", 4, [0.0] * 8 + [50.0, 51.0, 52.0, 53.0]).tail(4),
        ]
    )
    keys = {(row["symbol"], row["asof"]): row for row in series_keys(bars.lazy()).to_dicts()}
    dupont, dow = keys["DD", day(9)], keys["DOW", day(9)]
    assert (dupont["start"], dupont["bars"]) == (day(1), 12)
    assert (dow["start"], dow["bars"]) == (day(9), 4)
    assert keys["DWDP", day(5)]["key"] == dupont["key"] != dow["key"]
    assert keys["DOW", day(4)]["key"] == dow["key"]


def test_the_beginning_two_histories_share_belongs_to_the_one_that_trades_on() -> None:
    old = [10.0, 11.0, 12.0, 11.5, 12.5, 13.0]
    later = [0.0] * 10
    bars = pl.concat(
        [
            # Arlington's AI became its AAIC; C3.ai took the symbol after a pause and trades longer.
            history("AAIC", 9, [*old, 13.5, 14.0, 14.5]),
            history("AI", 9, old),
            history("AI", 9, [*later, 50.0, 51.0, 52.0, 53.0, 54.0, 55.0, 56.0, 57.0]).tail(8),
            # The symbol's third holder, behind both.
            history("AI", 30, old),
            history("AI", 30, [*later, 50.0, 51.0, 52.0, 53.0, 54.0]).tail(5),
            history("AI", 30, [*later, *later, 70.0, 71.0, 72.0]).tail(3),
        ]
    )
    keys = {(row["symbol"], row["asof"]): row for row in series_keys(bars.lazy()).to_dicts()}
    assert (keys["AAIC", day(9)]["start"], keys["AAIC", day(9)]["bars"]) == (day(1), 9)
    assert (keys["AI", day(9)]["start"], keys["AI", day(9)]["bars"]) == (day(11), 8)
    # The second holder's trades went on under it, so the third begins with its own.
    assert (keys["AI", day(30)]["start"], keys["AI", day(30)]["bars"]) == (day(21), 3)
    assert len({row["key"] for row in keys.values()}) == 3


def test_a_historys_length_counts_no_placeholder_bars() -> None:
    # Alpaca carries a delisted symbol's last close on without trades (AACI, now RZLV).
    ended = history("AACI", 0, [10.0, 11.0, 12.0, 11.5, 12.5, 12.5, 12.5]).with_columns(
        pl.when(pl.col("session") > day(5)).then(0).otherwise("volume").alias("volume")
    )
    keys = series_keys(ended.lazy())
    assert keys.get_column("bars").item() == 5


def traded(name: str, value: str, sessions: range, offset: int = 0) -> pl.DataFrame:
    """Bars of each session whose volumes tell one listing's trades from another's."""
    close = [float(10 + i % 7) for i in sessions]
    return pl.DataFrame(
        {
            name: value,
            "session": [day(i) for i in sessions],
            "open": close,
            "high": close,
            "low": close,
            "close": close,
            "volume": [1_000 * (offset + 1) + i for i in sessions],
        }
    )


def test_a_history_goes_on_with_its_symbols_own_trades() -> None:
    trades = pl.concat(
        [
            # Rite Aid's answer begins at its reverse split, and Neogen's ends at a merger.
            traded("key", "rad", range(60, 100), 1),
            traded("key", "neog", range(50), 2),
            # Whole Foods' WFM, and a company that took the symbol months later.
            traded("key", "wfm", range(40), 3),
        ]
    )
    own = pl.concat(
        [
            traded("symbol", "RAD", range(100), 1),
            traded("symbol", "NEOG", range(55), 2),
            # A pause of a week, and one of months.
            traded("symbol", "NEOG", range(62, 90), 2),
            traded("symbol", "WFM", range(40), 3),
            traded("symbol", "WFM", range(120, 160), 4),
        ]
    )

    whole, loose = completed(trades, own, SESSIONS)

    sessions = {
        key: sorted((when - START).days for when in group.get_column("session"))
        for (key,), group in whole.group_by("key")
    }
    assert sessions == {
        "rad": list(range(100)),
        "neog": [*range(55), *range(62, 90)],
        "wfm": list(range(40)),
    }
    assert loose.get_column("symbol").unique().to_list() == ["WFM"]
    found = unfound(loose, pl.Series(["WFM"]))
    assert found.get_column("key").n_unique() == 1
    assert found.height == 40
    assert unfound(loose, pl.Series(["RAD"])).is_empty()


def test_leftover_trades_at_an_answers_end_do_not_hide_that_its_symbol_traded_on() -> None:
    # Neogen's answer ends with a week of a few hundred shares beside the symbol's millions.
    trades = pl.concat(
        [traded("key", "neog", range(50), 2), traded("key", "neog", range(50, 55), 0)]
    )
    whole, loose = completed(trades, traded("symbol", "NEOG", range(100), 2), SESSIONS)
    assert sorted((when - START).days for when in whole.get_column("session")) == list(range(100))
    assert loose.get_column("session").to_list() == [day(i) for i in range(50, 55)]


def test_a_security_whose_trades_a_longer_one_carries_repeats_it() -> None:
    trades = pl.concat(
        [
            traded("security", "dowdupont", range(100), 1),
            traded("security", "dd-since-2019", range(60, 100), 1),
            # The last weeks of it, as an answer of another date holds them.
            traded("security", "tail", range(90, 100), 1),
            traded("security", "old-dupont", range(50), 2),
            # A shell with a trade like another's.
            traded("security", "shell", range(3, 5), 2),
        ]
    )
    assert repeats(trades).rows() == [("dd-since-2019", "dowdupont"), ("tail", "dowdupont")]


def test_a_single_corrected_bar_belongs_to_the_history_around_it() -> None:
    own = traded("symbol", "RBLX", range(100))
    trades = traded("key", "rblx", range(100)).with_columns(
        pl.when(pl.col("session") == day(50)).then(7).otherwise("volume").alias("volume")
    )
    whole, loose = completed(trades, own, SESSIONS)
    assert whole.height == 100
    assert loose.is_empty()


def test_a_long_pause_starts_a_new_security() -> None:
    # Super Micro, delisted in 2018 and listed again in 2020, against a halt of a week.
    paused = pl.concat([traded("key", "smci", range(20)), traded("key", "smci", range(60, 80))])
    halted = pl.concat([traded("key", "halt", range(20)), traded("key", "halt", range(26, 40))])
    trades = pl.concat([paused, halted]).with_columns(
        (pl.col("session") - START).dt.total_days().alias("session_ordinal")
    )
    assert spells(trades).group_by("security").len().sort("security").rows() == [
        ("halt.0", 34),
        ("smci.0", 20),
        ("smci.1", 20),
    ]
