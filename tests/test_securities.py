from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop.steps.securities import (
    match_queries,
    series_keys,
    symbol_intervals,
    trading_segments,
)

START = date(2024, 1, 1)
SESSIONS = pl.DataFrame({"session": [START + timedelta(days=day) for day in range(200)]})


def day(index: int) -> date:
    return START + timedelta(days=index)


def bars(key: str, traded: range, idle: range = range(0)) -> pl.DataFrame:
    rows = [{"key": key, "session": day(i), "volume": 100} for i in traded]
    rows += [{"key": key, "session": day(i), "volume": 0} for i in idle]
    return pl.DataFrame(rows, schema={"key": pl.String, "session": pl.Date, "volume": pl.Int64})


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


def test_a_long_run_without_trades_splits_a_history() -> None:
    # Sears: trades, two years of zero-volume placeholders, then another security's trades.
    frame = pl.concat([bars("k", range(20), idle=range(20, 40)), bars("k", range(40, 60))])
    segments = trading_segments(frame, SESSIONS)
    assert segments.select("security", "first_session", "last_session").rows() == [
        ("k.0", day(0), day(19)),
        ("k.1", day(40), day(59)),
    ]


def test_a_short_pause_keeps_one_segment() -> None:
    frame = pl.concat([bars("k", range(20)), bars("k", range(25, 40))])
    assert trading_segments(frame, SESSIONS).height == 1


def test_queries_keep_the_nearest_segment_during_which_their_company_filed() -> None:
    # One ticker, two holders: an old company until day 19, a new one listed from day 100.
    segments = trading_segments(
        pl.concat(
            [
                bars("k", range(20)),
                bars("k", range(100, 120)),
                bars("idle", range(0), idle=range(5)),
            ]
        ),
        SESSIONS,
    )
    keys = pl.DataFrame(
        {
            "symbol": ["T", "T", "T", "T", "IDLE"],
            "asof": [day(i) for i in (10, 80, 60, 70, 10)],
            "key": ["k"] * 4 + ["idle"],
        }
    )
    queries = pl.DataFrame(
        {
            "cik": [1, 2, 3, 4, 5, 6],
            "symbol": ["T", "T", "T", "T", "IDLE", "NONE"],
            "asof": [day(i) for i in (10, 80, 60, 70, 10, 10)],
            "valid_on_basis": [
                "cover_page",
                # A stale capture listing the old company's ticker long after its last trade.
                "stale_ticker_file",
                # The new company's ticker listed in SEC's file before its listing.
                "ticker_file",
                "ticker_file",
                "cover_page",
                "cover_page",
            ],
        }
    )

    def filed(cik: int, when: int) -> tuple[int, datetime]:
        return cik, datetime.combine(day(when), datetime.min.time(), UTC)

    filings = pl.DataFrame(
        [filed(1, 5), filed(2, 5), filed(3, 110), filed(4, 400), filed(5, 3), filed(6, 5)],
        schema={"cik": pl.Int64, "accepted_at": pl.Datetime("us", "UTC")},
        orient="row",
    )
    owners = match_queries(queries, keys, segments, SESSIONS, filings)
    status = {row["cik"]: (row["status"], row["security"]) for row in owners.iter_rows(named=True)}
    assert status[1] == ("matched", "k.0")
    assert status[2] == ("matched", "k.0")
    assert status[3] == ("matched", "k.1")
    # A company that filed during neither segment holds neither.
    assert status[4] == ("no_filings_while_trading", None)
    assert status[5] == ("no_trades", None)
    assert status[6] == ("no_bars", None)


def name_change(old: str, new: str, when: date) -> dict[str, object]:
    return {"symbol": old, "new_symbol": new, "effective_date": when}


def segment(security: str, first: date, last: date) -> dict[str, object]:
    return {"security": security, "first_session": first, "last_session": last}


def test_symbol_intervals_follow_renames_between_and_around_anchors() -> None:
    changes = pl.DataFrame(
        [
            name_change("ABC", "COR", day(120)),
            # An older rename into COR by another security, before this one traded.
            name_change("XYZ", "COR", day(0)),
            name_change("FB", "META", day(60)),
            name_change("META", "META", day(90)),
            name_change("PRAN", "ATHE", day(20)),
        ]
    )
    # Beta's rename from OLD to NEW is missing from the records.
    segments = pl.DataFrame(
        [
            segment("cencora", day(1), day(199)),
            segment("meta", day(1), day(199)),
            segment("alterity", day(1), day(800)),
            segment("beta", day(1), day(800)),
        ]
    )
    anchors = pl.DataFrame(
        {
            "security": ["cencora", "cencora", "meta", "alterity", "alterity", "beta", "beta"],
            "symbol": ["ABC", "COR", "META", "ATHE", "PRAN", "NEW", "OLD"],
            # SEC's file still listed PRAN for Alterity long after its rename to ATHE.
            "asof": [day(i) for i in (50, 150, 100, 180, 560, 300, 400)],
            "first_seen": [day(i) for i in (1, 140, 70, 170, 1, 250, 1)],
        }
    )
    intervals = symbol_intervals(anchors, segments, changes)
    rows = {
        security: group.select("symbol", "valid_from", "valid_to").rows()
        for (security,), group in intervals.group_by("security")
    }
    assert rows["cencora"] == [("ABC", day(1), day(120)), ("COR", day(120), None)]
    assert rows["meta"] == [("FB", day(1), day(60)), ("META", day(60), None)]
    assert rows["alterity"] == [("PRAN", day(1), day(20)), ("ATHE", day(20), None)]
    # Without a rename on record, symbols follow the order in which they were first seen.
    assert rows["beta"] == [("OLD", day(1), day(250)), ("NEW", day(250), None)]
