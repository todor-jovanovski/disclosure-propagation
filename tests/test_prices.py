from datetime import date, timedelta

import polars as pl

from disprop.steps.prices import query_dates

END = date(2026, 12, 4)


def listing(cik: int, symbol: str, valid_on: date, last_seen: date) -> dict:
    return {
        "cik": cik,
        "symbol": symbol,
        "valid_on": valid_on,
        "valid_on_basis": "ticker_file",
        "last_seen": pl.Series([last_seen]).cast(pl.Datetime("us", "UTC"))[0],
    }


def test_a_symbol_is_asked_for_on_days_its_company_had_it_and_it_traded() -> None:
    listed = date(2020, 7, 10)
    listings = pl.DataFrame(
        [
            # CA was bought in November 2018, and another CA trades since; SEC's file still had it.
            listing(1, "CA", listed, date(2021, 10, 1)),
            # A subsidiary that reported on after its delisting.
            listing(2, "SCTY", date(2017, 3, 1), date(2020, 6, 1)),
            # Over the counter when first listed, on Nasdaq since February 2022.
            listing(3, "SBFM", listed, END),
            listing(4, "KO", listed, END),
            # Never traded on an exchange, and one whose symbol traded only after it had it.
            listing(5, "OTCQ", listed, END),
            listing(6, "LATER", listed, date(2021, 1, 4)),
            # Bankrupt in 2017; another ADPT listed in 2019, while SEC's file still had the first.
            listing(7, "ADPT", date(2017, 8, 28), date(2019, 9, 7)),
        ]
    )
    reports = pl.DataFrame(
        {
            "cik": [1, 2, 3, 4, 5, 6, 7],
            "date": [date(2018, 11, 5), date(2017, 3, 1), END, END, END, END, date(2017, 10, 2)],
        }
    )
    notices = pl.DataFrame({"cik": [1, 2, 4], "date": [
        date(2018, 11, 5), date(2016, 11, 21), date(2019, 8, 5)
    ]})  # fmt: skip
    daily = pl.date_range(date(2016, 1, 4), END, "1d", eager=True)
    own = pl.concat(
        [
            pl.DataFrame({"symbol": "CA", "session": daily}),
            pl.DataFrame({"symbol": "KO", "session": daily}),
            pl.DataFrame({"symbol": "ADPT", "session": daily.filter(daily < date(2017, 4, 20))}),
            pl.DataFrame({"symbol": "ADPT", "session": daily.filter(daily > date(2019, 6, 26))}),
            pl.DataFrame({"symbol": "SBFM", "session": daily.filter(daily >= date(2022, 2, 15))}),
            pl.DataFrame({"symbol": "LATER", "session": daily.filter(daily >= date(2023, 1, 2))}),
        ]
    )

    dates = query_dates(listings, reports, notices, own)

    assert dates.select("symbol", "asof", "valid_on_basis").rows() == [
        # A company that is gone, before its end as well.
        ("CA", date(2018, 11, 5) - timedelta(days=14), "before_the_end"),
        ("CA", listed, "ticker_file"),
        ("SCTY", date(2016, 11, 21) - timedelta(days=14), "before_the_end"),
        ("SCTY", date(2017, 3, 1), "ticker_file"),
        ("SBFM", date(2022, 2, 15), "first_trade"),
        ("KO", listed, "ticker_file"),
        ("OTCQ", listed, "ticker_file"),
        ("LATER", listed, "ticker_file"),
        ("ADPT", date(2017, 8, 28), "ticker_file"),
    ]
