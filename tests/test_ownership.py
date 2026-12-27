from datetime import date, timedelta

import polars as pl

from disprop.ownership import stretches

DATA_START, DATA_END = date(2016, 1, 4), date(2023, 12, 29)
WEEKDAYS = [
    day
    for day in (date(2015, 1, 1) + timedelta(days=n) for n in range(3290))
    if day.weekday() < 5 and day <= DATA_END
]
CALENDAR = pl.DataFrame({"session": WEEKDAYS})
SEEN = {"cik": pl.Int64(), "symbol": pl.String(), "date": pl.Date()}

Seen = list[tuple[int, str, date]]


def sessions(security: str, first: date = DATA_START, last: date = DATA_END) -> pl.DataFrame:
    days = [day for day in WEEKDAYS if first <= day <= last]
    return pl.DataFrame({"security": [security] * len(days), "session": days})


def reports(*spans: tuple[int, date, date], joint: list[tuple[int, date]] | None = None) -> (
    pl.DataFrame
):  # fmt: skip
    """Each company's quarterly reports from a first day through a last, and those filed jointly."""
    rows = [(cik, f"{cik}-{day}", day) for cik, first, last in spans
            for day in [*pl.date_range(first, last, "90d", eager=True), last]]  # fmt: skip
    rows += [(cik, f"joint-{day}", day) for cik, day in joint or []]
    return pl.DataFrame(
        rows, schema={"cik": pl.Int64, "accession": pl.String, "date": pl.Date}, orient="row"
    ).unique()


def held(
    companies: dict[str, list[int]],
    filed: pl.DataFrame,
    covers: Seen,
    captures: Seen,
    traded: pl.DataFrame | None = None,
    symbols: Seen | None = None,
) -> dict[str, list[tuple[int, date]]]:
    """Each security's holders; every security trades under "SYM" unless `symbols` says more."""
    names = symbols or [(0, "SYM", DATA_START)]
    traded = traded if traded is not None else sessions("s")
    spans = pl.DataFrame(
        [
            {"security": security, "symbol": symbol, "valid_from": start,
             "valid_to": names[n + 1][2] if n + 1 < len(names) else None}
            for security in companies for n, (_, symbol, start) in enumerate(names)
        ],
        schema_overrides={"valid_to": pl.Date},
    )  # fmt: skip
    matched = pl.DataFrame(
        [{"cik": cik, "security": security} for security, ciks in companies.items() for cik in ciks]
    )
    found, _ = stretches(
        matched,
        spans,
        traded,
        CALENDAR,
        pl.DataFrame(covers, schema=SEEN, orient="row"),
        pl.DataFrame(captures, schema=SEEN, orient="row"),
        filed,
    )
    return {
        security: found.filter(security=security).select("cik", "since").rows()
        for security in companies
    }


def yearly(cik: int, first: int, last: int, symbol: str = "SYM") -> Seen:
    return [(cik, symbol, date(year, 2, 20)) for year in range(first, last + 1)]


def monthly(cik: int, first: date, last: date) -> Seen:
    return [(cik, "SYM", day) for day in pl.date_range(first, last, "1mo", eager=True)]


START = date(2015, 1, 1)


def test_a_successor_takes_over_when_the_old_registrant_files_its_last_report() -> None:
    # SEC's ticker file keeps the old registrant for a month more.
    filed = reports((1, START, date(2021, 5, 14)), (2, date(2021, 3, 1), DATA_END))
    captures = [
        *monthly(1, date(2020, 7, 10), date(2021, 6, 10)),
        *monthly(2, date(2021, 7, 10), date(2023, 12, 10)),
    ]
    found = held({"s": [1, 2]}, filed, yearly(1, 2015, 2021) + yearly(2, 2022, 2023), captures)
    assert found["s"] == [(1, START), (2, date(2021, 5, 15))]


def test_a_subsidiary_that_reports_on_gives_way_to_its_new_parents_first_report() -> None:
    parent = date(2018, 10, 1)
    filed = reports((1, START, DATA_END), (2, parent, DATA_END))
    covers = yearly(1, 2015, 2018) + yearly(2, 2019, 2023)
    assert held({"s": [1, 2]}, filed, covers, [])["s"] == [(1, START), (2, parent)]


def test_a_symbol_from_another_exchange_on_a_cover_page_takes_no_trades() -> None:
    # Two cover pages of a company listed abroad, amid the listed one's.
    filed = reports((1, START, DATA_END), (2, date(2017, 7, 25), date(2019, 7, 24)))
    covers = [*yearly(1, 2015, 2023), (2, "SYM", date(2018, 2, 28)), (2, "SYM", date(2019, 2, 28))]
    assert held({"s": [1, 2]}, filed, covers, [])["s"] == [(1, START)]


def test_the_ticker_file_rules_out_a_company_it_never_gives_the_symbol() -> None:
    # The listed bank tagged no cover page before 2020; the shell did. The file of 2017, a list of
    # 2015, has the bank alone.
    filed = reports((1, START, DATA_END), (2, date(2015, 3, 31), DATA_END))
    shell = [(2, "SYM", date(2016, 12, 7)), (2, "SYM", date(2018, 1, 26))]
    covers = shell + yearly(1, 2020, 2023)
    assert 2 in dict(held({"s": [1, 2]}, filed, covers, [])["s"])
    listed = [(1, "SYM", date(2017, 8, 28))]
    assert held({"s": [1, 2]}, filed, covers, listed)["s"] == [(1, START)]


def test_the_file_of_2015_says_nothing_of_a_company_that_registered_later() -> None:
    first = date(2016, 1, 4)
    filed = reports((1, START, first), (2, first, date(2019, 4, 3)))
    covers = [(1, "SYM", date(2015, 2, 20)), *yearly(2, 2016, 2019)]
    found = held(
        {"s": [1, 2]}, filed, covers, [(1, "SYM", date(2017, 8, 28))],
        traded=sessions("s", last=date(2019, 4, 3)),
    )  # fmt: skip
    assert found["s"] == [(1, START), (2, first + timedelta(days=1))]


def test_a_cover_page_naming_another_symbol_denies_the_security() -> None:
    # Match Group's shares until July 2020, when IAC took its name and symbol.
    merged = date(2020, 7, 1)
    filed = reports((1, date(2015, 11, 24), merged), (2, START, DATA_END))
    covers = [(1, "SYM", date(2020, 2, 27)), *yearly(2, 2016, 2020, "IAC"), *yearly(2, 2021, 2023)]
    found = held({"s": [1, 2]}, filed, covers, monthly(2, date(2020, 8, 1), DATA_END))
    assert found["s"][-2:] == [(1, date(2015, 11, 24)), (2, date(2020, 7, 2))]


def test_a_new_holder_takes_over_when_the_shares_it_had_before_end() -> None:
    # Tyco's own shares ended with its merger with Johnson Controls, whose symbol it took; the old
    # Johnson Controls went on reporting.
    merged = date(2016, 9, 2)
    filed = reports((1, START, date(2016, 12, 12)), (2, START, DATA_END))
    covers = [(1, "SYM", date(2015, 11, 18)), (2, "SYM", date(2016, 11, 23)),
              *yearly(2, 2017, 2023)]  # fmt: skip
    found = held(
        {"s": [1, 2], "tyc": [2]}, filed, covers, [],
        traded=pl.concat([sessions("s"), sessions("tyc", last=merged)]),
    )  # fmt: skip
    assert found["s"] == [(1, START), (2, date(2016, 9, 3))]
    assert found["tyc"] == [(2, date.min)]


def test_a_merged_blank_checks_shares_pass_on_with_their_new_symbol() -> None:
    # Altimeter Growth became Grab on 2 December 2021; Grab's first report came later.
    merged = date(2021, 12, 2)
    filed = reports((1, date(2020, 10, 1), date(2021, 11, 10)), (2, date(2021, 12, 13), DATA_END))
    covers = [(1, "AGC", date(2021, 11, 10)), *yearly(2, 2022, 2023, "GRAB")]
    symbols = [(0, "AGC", date(2020, 12, 1)), (0, "GRAB", merged)]
    traded = pl.concat([sessions("other"), sessions("s", date(2020, 12, 1))])
    found = held({"s": [1, 2]}, filed, covers, [], traded, symbols)
    assert found["s"] == [(1, date(2020, 12, 1)), (2, merged)]


def test_a_symbol_changed_long_after_the_old_registrant_fell_silent_says_nothing() -> None:
    # Coca-Cola European Partners took over CCE in 2016 and renamed it CCEP in 2018.
    silent = date(2016, 8, 1)
    filed = reports((1, START, silent), (2, date(2016, 5, 1), DATA_END))
    symbols = [(0, "CCE", DATA_START), (0, "CCEP", date(2018, 11, 7))]
    covers = [*yearly(1, 2015, 2016, "CCE"), *yearly(2, 2020, 2023, "CCEP")]
    found = held({"s": [1, 2]}, filed, covers, [], symbols=symbols)
    assert found["s"] == [(1, START), (2, silent + timedelta(days=1))]


def test_a_symbol_changed_long_before_the_old_registrant_fell_silent_says_nothing() -> None:
    # BrightSphere left OMAM for BSIG in 2018 and moved from London to Delaware in July 2019.
    moved = date(2019, 7, 12)
    filed = reports((1, START, moved), (2, date(2019, 7, 15), DATA_END))
    symbols = [(0, "OMAM", DATA_START), (0, "BSIG", date(2018, 3, 26))]
    covers = [*yearly(1, 2015, 2018, "OMAM")[:3], *yearly(2, 2020, 2023, "BSIG")]
    found = held({"s": [1, 2]}, filed, covers, [], symbols=symbols)
    assert found["s"] == [(1, START), (2, moved + timedelta(days=1))]


def test_where_nobody_claims_a_security_the_reports_tell_the_successor() -> None:
    filed = reports((1, START, date(2016, 2, 3)), (2, date(2016, 3, 17), date(2017, 7, 24)))
    traded = sessions("s", last=date(2017, 7, 24))
    found = held({"s": [1, 2]}, filed, [], [], traded=traded)
    assert found["s"] == [(1, START), (2, date(2016, 2, 4))]


def test_a_newly_listed_company_holds_its_shares_before_its_first_report() -> None:
    # Quotient left the symbol in 2015; Coupa listed under it a year later and reported in December.
    listed = date(2016, 10, 6)
    filed = reports((1, START, DATA_END), (2, date(2016, 12, 5), DATA_END))
    covers = yearly(1, 2017, 2023, "QUOT") + yearly(2, 2017, 2023)
    found = held(
        {"s": [1, 2], "other": [3]}, filed, covers, [],
        traded=pl.concat([sessions("s", first=listed), sessions("other")]),
        symbols=[(0, "SYM", listed)],
    )  # fmt: skip
    assert found["s"] == [(2, listed)]


def test_a_joint_report_favors_neither_registrant() -> None:
    # A holding company and its subsidiary file one annual report, whose cover page both share;
    # the ticker file has the holding.
    formed = date(2018, 10, 1)
    days = [date(year, 2, 20) for year in range(2019, 2024)]
    filed = reports(
        (1, START, date(2018, 8, 1)), (2, formed, DATA_END),
        joint=[(cik, day) for cik in (1, 2) for day in days],
    )  # fmt: skip
    covers = yearly(1, 2015, 2023) + yearly(2, 2019, 2023)
    found = held({"s": [1, 2]}, filed, covers, monthly(2, date(2020, 7, 10), DATA_END))
    assert found["s"] == [(1, START), (2, date(2018, 8, 2))]
