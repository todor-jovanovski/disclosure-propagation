from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from disprop.steps.universe import (
    ads_ratio_history,
    build_universe,
    session_owners,
    share_history,
)

START = date(2019, 1, 1)


def day(index: int) -> date:
    return START + timedelta(days=index)


def at(index: int) -> datetime:
    return datetime.combine(day(index), datetime.min.time(), UTC)


def traded(
    security: str, symbol: str, days: range, close: float, volume: int = 100
) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "security": security,
                "session": day(i),
                "symbol": symbol,
                "close": close,
                "volume": volume,
                "ret": 0.0,
            }
            for i in days
        ],
        schema={
            "security": pl.String,
            "session": pl.Date,
            "symbol": pl.String,
            "close": pl.Float64,
            "volume": pl.Int64,
            "ret": pl.Float64,
        },
    )


def evidence(*rows: tuple[str, int, int, str]) -> pl.DataFrame:
    return pl.DataFrame(
        [{"security": s, "cik": c, "date": day(d), "kind": k} for s, c, d, k in rows],
        schema={"security": pl.String, "cik": pl.Int64, "date": pl.Date, "kind": pl.String},
    )


def test_a_successor_takes_over_from_its_first_filing() -> None:
    # Disney: the old registrant's cover pages, then the new holding company's first filing.
    sessions = traded("dis", "DIS", range(100), 100.0)
    owners = session_owners(
        sessions,
        evidence(
            ("dis", 1, 0, "cover_page"),
            ("dis", 1, 10, "first_filing"),
            ("dis", 2, 60, "first_filing"),
            ("dis", 2, 90, "cover_page"),
        ),
    )
    by_day = dict(owners.select("session", "cik").rows())
    assert (by_day[day(0)], by_day[day(59)], by_day[day(60)], by_day[day(99)]) == (1, 1, 2, 2)


def test_on_a_shared_date_the_company_in_the_ticker_file_wins() -> None:
    # A parent and a subsidiary file one annual report; SEC's ticker file maps the parent.
    sessions = traded("eix", "EIX", range(30), 50.0)
    owners = session_owners(
        sessions,
        evidence(
            ("eix", 2, 0, "cover_page"),
            ("eix", 1, 0, "cover_page"),
            ("eix", 1, 20, "ticker_file"),
        ),
    )
    assert set(owners.get_column("cik").to_list()) == {1}


def test_universe_sizes_dual_class_and_depositary_shares_and_excludes_blank_checks() -> None:
    sessions = pl.concat(
        [
            # Berkshire: a total share count in Class A units, and two classes.
            traded("brka", "BRK.A", range(5), 600_000.0, volume=10),
            traded("brkb", "BRK.B", range(5), 400.0, volume=100_000),
            # TSMC: ordinary shares outstanding, ADSs of five shares each.
            traded("tsm", "TSM", range(5), 200.0),
            traded("spac", "SPAC", range(5), 10.0),
        ]
    )
    owned = sessions.select(
        "security",
        "session",
        pl.col("security").replace_strict({"brka": 1, "brkb": 1, "tsm": 2, "spac": 3}).alias("cik"),
    )
    cover_pages = pl.DataFrame(
        {
            "cik": [2],
            "form": ["20-F"],
            "trading_symbol": ["TSM"],
            "accepted_at": [at(-30)],
            "security_title": ["American Depositary Shares, each representing five Common Shares"],
        }
    )
    facts = pl.DataFrame(
        {
            "cik": [1, 2, 3],
            "concept": ["WeightedAverageNumberOfSharesOutstandingBasic"]
            + ["EntityCommonStockSharesOutstanding"] * 2,
            "unit": ["shares"] * 3,
            "value": [1_440_000.0, 25_930_000_000.0, 1_000_000.0],
            "period_end": [day(-60)] * 3,
            "accession": ["a1", "a2", "a3"],
            "filed": [day(-20)] * 3,
        }
    )
    filings = pl.DataFrame(
        {"accession": ["a1", "a2", "a3"], "accepted_at": [at(-20)] * 3},
        schema={"accession": pl.String, "accepted_at": pl.Datetime("us", "UTC")},
    )
    sic = pl.DataFrame(
        {
            "cik": [1, 2, 3],
            "known_at": [at(-100)] * 3,
            "sic": ["6331", "3674", "6770"],
        },
        schema={"cik": pl.Int64, "known_at": pl.Datetime("us", "UTC"), "sic": pl.String},
    )
    universe = build_universe(
        sessions,
        owned,
        sic,
        share_history(facts, filings),
        ads_ratio_history(cover_pages),
        investment_companies=set(),
    )
    last = {
        row["cik"]: row
        for row in universe.filter(pl.col("session") == day(4)).iter_rows(named=True)
    }
    # The primary class is the one with the higher dollar volume.
    assert last[1]["symbol"] == "BRK.B"
    assert last[1]["market_cap"] == pytest.approx(1_440_000 * 600_000.0)
    assert last[2]["ads_ratio"] == 5
    assert last[2]["market_cap"] == pytest.approx(25_930_000_000 * 200.0 / 5)
    assert (last[3]["in_universe"], last[3]["exclusion"]) == (False, "blank_check")
    assert last[1]["in_universe"] and last[2]["in_universe"]


def test_a_20f_title_without_a_ratio_leaves_the_ratio_unknown() -> None:
    cover_pages = pl.DataFrame(
        {
            "cik": [1, 2],
            "form": ["20-F", "10-K"],
            "trading_symbol": ["TSM", "AAPL"],
            "accepted_at": [at(0), at(0)],
            "security_title": ["Common Shares", "Common Stock"],
        }
    )
    ratios = dict(ads_ratio_history(cover_pages).select("symbol", "ads_ratio").rows())
    assert ratios["AAPL"] == 1.0
    assert ratios["TSM"] != ratios["TSM"]  # NaN: unknown
