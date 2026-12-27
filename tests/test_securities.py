from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop.steps.securities import (
    match_queries,
    notes_symbols,
    security_kinds,
    settle_ended,
    symbol_intervals,
    unfound_matches,
)

START = date(2024, 1, 1)
SESSIONS = pl.DataFrame({"session": [START + timedelta(days=day) for day in range(200)]})


def day(index: int) -> date:
    return START + timedelta(days=index)


def test_queries_keep_the_nearest_segment_during_which_their_company_filed() -> None:
    # One ticker, two holders: an old company until day 19, a new one listed from day 100.
    segments = pl.DataFrame(
        {
            "key": ["k", "k"],
            "security": ["k.0", "k.1"],
            "first_session": [day(0), day(100)],
            "last_session": [day(19), day(119)],
            "first_ordinal": [0, 100],
            "last_ordinal": [19, 119],
        }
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


def security_bars(
    security: str, sessions: range, query_symbol: str, offset: int = 0
) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "security": security,
            "session": [day(i) for i in sessions],
            "close": [float(i) for i in sessions],
            "volume": [1_000 + i + offset for i in sessions],
            "query_symbol": query_symbol,
        }
    )


def literal_bars(symbol: str, sessions: range, offset: int = 0) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "symbol": symbol,
            "session": [day(i) for i in sessions],
            "close": [float(i) for i in sessions],
            "volume": [1_000 + i + offset for i in sessions],
        }
    )


def test_a_company_that_is_gone_keeps_what_traded_as_its_own() -> None:
    def found(cik: int, symbol: str, early: str | None, late: str | None) -> list[dict]:
        return [
            {"cik": cik, "symbol": symbol, "asof": day(asof), "valid_on_basis": basis, "key": None,
             "security": security, "status": "matched" if security else "no_bars"}
            for asof, basis, security in (
                (90, "before_the_end", early), (150, "ticker_file", late))
        ]  # fmt: skip

    matched = pl.DataFrame(
        [
            # SVB: the symbol came with the bankruptcy, after the last trade.
            *found(2, "SIVBQ", None, "svb"),
            # Blue Buffalo: a fund with a history of its own took the symbol.
            *found(3, "BUFF", "pets", "fund"),
            # Key Energy listed its shares anew after a bankruptcy, and reported on.
            *found(4, "KEG", "old", "new"),
            *found(5, "SAME", "same", "same"),
            {**found(6, "KO", None, "ko")[1]},
        ]
    ).drop("key")
    held = [
        ("svb", range(80), 1),
        ("pets", range(100), 2), ("fund", range(50, 200), 3), ("old", range(60), 4),
        ("new", range(70, 100), 4), ("same", range(100), 5), ("ko", range(200), 6),
    ]  # fmt: skip
    trades = pl.concat(
        [security_bars(name, sessions, "-", offset) for name, sessions, offset in held]
    )
    own = pl.concat(
        [
            literal_bars("BUFF", range(100), 2),
            literal_bars("BUFF", range(120, 200), 3),
            literal_bars("KEG", range(60), 4),
            literal_bars("KEG", range(70, 100), 4),
        ]
    )
    filings = pl.DataFrame(
        [
            (cik, datetime.combine(day(when), datetime.min.time(), UTC))
            for cik in range(1, 7)
            for when in (0, 105)
        ],
        schema={"cik": pl.Int64, "accepted_at": pl.Datetime("us", "UTC")},
        orient="row",
    )

    settled = settle_ended(matched, trades, own, filings)

    assert settled.select("symbol", "security").rows() == [
        ("SIVBQ", "svb"),
        ("BUFF", "pets"),
        ("KEG", "old"),
        ("KEG", "new"),
        ("SAME", "same"),
        ("KO", "ko"),
    ]


def test_a_spell_no_query_found_goes_to_the_company_listed_with_its_symbol_then() -> None:
    def trades(security: str, sessions: range, offset: int) -> pl.DataFrame:
        bars = security_bars(security, sessions, "-", offset)
        return bars.with_columns(pl.Series("session_ordinal", list(sessions), pl.Int64))

    # Super Micro before its delisting, a symbol long given up by its company, one whose company
    # had stopped filing, and one of a company that was never listed with it.
    unfound = pl.concat(
        [
            trades("smci.0", range(60), 1),
            trades("mlnk.1", range(100, 190), 2),
            trades("buff.1", range(100, 190), 3),
            trades("none.0", range(60), 4),
        ]
    )
    own = pl.concat(
        [
            literal_bars("SMCI", range(60), 1),
            literal_bars("MLNK", range(100, 190), 2),
            literal_bars("BUFF", range(100, 190), 3),
            literal_bars("NONE", range(60), 4),
        ]
    ).with_columns(((pl.col("session") - START).dt.total_days()).alias("session_ordinal"))

    def seen(cik: int, symbol: str, first: date, last: date) -> dict:
        return {"cik": cik, "symbol": symbol, "from_archive": False,
                "first_seen": datetime.combine(first, datetime.min.time(), UTC),
                "last_seen": datetime.combine(last, datetime.min.time(), UTC)}  # fmt: skip

    listings = pl.DataFrame(
        [
            seen(1, "SMCI", day(150), day(190)),
            seen(2, "MLNK", date(2020, 1, 1), date(2022, 6, 1)),
            seen(3, "BUFF", day(0), day(150)),
        ]
    )
    filings = pl.DataFrame(
        [(cik, datetime.combine(when, datetime.min.time(), UTC))
         for cik, when in ((1, day(30)), (2, day(150)), (3, date(2023, 6, 1)))],
        schema={"cik": pl.Int64, "accepted_at": pl.Datetime("us", "UTC")}, orient="row",
    )  # fmt: skip
    matched = pl.DataFrame(
        {"cik": [1], "symbol": ["SMCI"], "asof": [day(190)], "valid_on_basis": ["ticker_file"],
         "security": ["smci.1"], "status": ["matched"]}
    )  # fmt: skip

    found = unfound_matches(matched, unfound, own, listings, filings)

    assert found.select("cik", "symbol", "asof", "security", "status").rows() == [
        (1, "SMCI", day(0), "smci.0", "matched")
    ]


def test_symbol_intervals_date_each_switch_by_the_bars_traded_under_each_symbol() -> None:
    traded = pl.concat(
        [
            security_bars("aviragen", range(30), "VXRT"),
            security_bars("unexplained", range(10), "ABC", offset=3),
        ]
    )
    symbol_bars = pl.concat(
        [
            literal_bars("BOTA", range(8)),
            # Session 8 traded under a symbol never queried: it keeps the symbol before it.
            literal_bars("AVIR", range(9, 20)),
            literal_bars("VXRT", range(20, 30)),
            # Another security's trades under a reused symbol match none of these sessions.
            literal_bars("BOTA", range(10, 30), offset=7),
            # A shell's two sessions that happen to equal the unexplained security's.
            literal_bars("SHEL", range(4, 6), offset=3),
        ]
    )
    known = pl.DataFrame({"security": ["aviragen", "unexplained"], "symbol": ["VXRT", "ABC"]})
    intervals = symbol_intervals(traded, symbol_bars, known)
    rows = {
        security: group.sort("valid_from").select("symbol", "valid_from", "valid_to").rows()
        for (security,), group in intervals.group_by("security")
    }
    assert rows["aviragen"] == [
        ("BOTA", day(0), day(9)),
        ("AVIR", day(9), day(20)),
        ("VXRT", day(20), None),
    ]
    # A security no symbol's bars explain keeps the symbol it was queried by.
    assert rows["unexplained"] == [("ABC", day(0), None)]


def cover_page(cik: int, symbol: str, title: str | None) -> dict[str, object]:
    return {"cik": cik, "trading_symbol": symbol, "security_title": title}


def test_notes_symbols_are_titled_only_as_notes_by_their_company() -> None:
    cover_pages = pl.DataFrame(
        [
            # Microsoft lists its notes under its share symbol.
            cover_page(1, "MSFT", "Common stock, $0.00000625 par value per share"),
            cover_page(1, "MSFT", "2.125% Notes due 2021"),
            cover_page(2, "BMO", "Common Shares"),
            cover_page(2, "FNGU", "MicroSectors FANG+ 3X Leveraged ETNs"),
            cover_page(3, "CTBB", "6.5% Notes Due 2056"),
            cover_page(3, "CTBB", None),
        ]
    )
    notes = notes_symbols(cover_pages)
    assert sorted(notes.rows()) == [(2, "FNGU"), (3, "CTBB")]


def test_security_kinds_find_notes_through_renames_and_funds_still_trading_or_archived() -> None:
    names_of = [
        "fngu", "fngb", "msft", "etf", "old", "ia", "unov", "gpja", "spcx", "hart", "circ", "jpm",
        "amj", "ppln",
    ]  # fmt: skip
    owners = pl.DataFrame(
        {
            "cik": [2, 2, 1, 4, 5, 6, 7, 8, 9, 10, 11, 12, 12, 12],
            "symbol": [
                "FNGU", "FNGB", "MSFT", "MGC", "OLD", "IA", "UNOV", "GPJA", "SPCX", "HART", "CIRC",
                "JPM", "AMJ", "PPLN",
            ],
            "security": names_of,
        }
    )  # fmt: skip
    symbols = dict(owners.select("security", "symbol").rows()[2:])
    intervals = pl.DataFrame(
        [
            # The old notes were renamed FNGA, and a new note took FNGU from FNGB.
            ("fngu", "FNGU", day(0), day(50)),
            ("fngu", "FNGA", day(50), None),
            ("fngb", "FNGB", day(0), day(60)),
            ("fngb", "FNGU", day(60), None),
            *((name, symbol, day(0), None) for name, symbol in symbols.items()),
        ],
        schema={
            "security": pl.String,
            "symbol": pl.String,
            "valid_from": pl.Date,
            "valid_to": pl.Date,
        },
        orient="row",
    )
    # The old company's history ended long before a fund took its symbol; HART and CIRC stopped
    # trading too.
    last = {"old": 10, "hart": 40, "circ": 40, "ppln": 40}
    segments = pl.DataFrame(
        {
            "security": names_of,
            "first_session": [day(0)] * len(names_of),
            "last_session": [day(last.get(name, 100)) for name in names_of],
            "last_ordinal": [last.get(name, 100) for name in names_of],
        }
    )
    notes = pl.DataFrame({"cik": [2], "symbol": ["FNGU"]})
    names = pl.DataFrame(
        {
            "symbol": ["MSFT", "MGC", "UNOV", "GPJA", "SPCX", "AMJ"],
            "name": [
                "Microsoft Corporation Common Stock",
                "Vanguard Morningstar Mega Cap ETF",
                "Innovator U.S. Equity Ultra Buffer ETF - November",
                "Georgia Power Company Series 2017A 5.00 Percent Junior Subordinated Notes",
                # The fund file still lists a closed fund's symbol that a new company took.
                "Space Exploration Technologies Corp. Class A Common Stock",
                "JPMorgan Chase Financial Company LLC Alerian MLP Index ETNs due 2044",
            ],
        }
    )
    # Archived captures of the fund file list HART and CIRC while they traded and OLD after its
    # history ended; a capture of the company file a month later also lists CIRC.
    fund_captures = pl.DataFrame(
        {"captured": [day(20), day(20), day(30)], "symbol": ["HART", "CIRC", "OLD"]}
    )
    company_captures = pl.DataFrame({"captured": [day(50)], "symbol": ["CIRC"]})
    # IA is in the fund file too, but a company lists it, so the caller leaves it out.
    kinds = security_kinds(
        owners,
        intervals,
        segments,
        notes,
        {"MGC", "OLD", "SPCX"},
        names,
        fund_captures,
        company_captures,
        pl.DataFrame({"cik": [1, 12], "symbol": ["MSFT", "JPM"]}),
    )
    assert dict(kinds.rows()) == {
        "fngu": "notes",
        "fngb": "notes",
        "msft": "equity",
        "etf": "fund",
        "old": "equity",
        "ia": "equity",
        "unov": "fund",
        "gpja": "notes",
        "spcx": "equity",
        "hart": "fund",
        "circ": "equity",
        # A bank that issues exchange-traded notes: its shares, a note named as one, and a note
        # called since, which no list names any more.
        "jpm": "equity",
        "amj": "notes",
        "ppln": "notes",
    }
