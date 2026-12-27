from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from disprop.share_counts import reported_counts
from disprop.steps.universe import (
    ads_ratio_history,
    build_universe,
    company_shares,
    one_company_per_trade,
    program_history,
    session_owners,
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


def holders(*rows: tuple[str, int, int]) -> pl.DataFrame:
    return pl.DataFrame(
        [{"security": security, "cik": cik, "since": day(since)} for security, cik, since in rows],
        schema={"security": pl.String, "cik": pl.Int64, "since": pl.Date},
    )


def test_each_session_belongs_to_the_company_that_held_the_security_then() -> None:
    owners = session_owners(
        traded("dis", "DIS", range(100), 100.0), holders(("dis", 1, 0), ("dis", 2, 60))
    )
    by_day = dict(owners.select("session", "cik").rows())
    assert (by_day[day(0)], by_day[day(59)], by_day[day(60)], by_day[day(99)]) == (1, 1, 2, 2)


def test_a_trade_two_securities_carry_belongs_to_the_company_with_the_latest_evidence() -> None:
    # Alcoa's AA history runs on into Alcoa Corporation's trades after the 2016 separation, while
    # the old Alcoa (cik 1) went on as Arconic.
    shared = traded("alcoa-corp", "AA", range(10, 20), 23.0)
    bars = pl.concat(
        [
            traded("old-aa", "AA", range(10), 30.0),
            shared.with_columns(pl.lit("old-aa").alias("security")),
            shared,
            # A shell's two sessions that happen to equal another's.
            traded("shell", "SHL", range(12, 14), 23.0),
        ]
    )
    found = holders(("old-aa", 1, 0), ("alcoa-corp", 2, 9), ("shell", 3, 0))
    evidence = found.rename({"since": "date"})
    owners = one_company_per_trade(session_owners(bars, found), bars, evidence)
    days = {
        cik: sorted(group.get_column("session").to_list())
        for (cik,), group in owners.group_by("cik")
    }
    assert days[1] == [day(i) for i in range(10)]
    assert days[2] == [day(i) for i in range(10, 20)]
    assert days[3] == [day(12), day(13)]


def test_a_trade_with_a_joint_reports_evidence_belongs_to_the_company_that_goes_on() -> None:
    # Healthcare Trust of America bought Healthcare Realty and took its name and symbol: the first
    # report after it names HR for both, the later ones for the buyer alone.
    shared = traded("old-hr", "HR", range(10, 20), 23.0)
    bars = pl.concat(
        [
            traded("old-hr", "HR", range(10), 30.0),
            shared,
            traded("hta", "HTA", range(10), 28.0),
            shared.with_columns(pl.lit("hta").alias("security")),
        ]
    )
    evidence = pl.DataFrame(
        {
            "security": ["old-hr", "old-hr", "hta", "hta", "hta"],
            "cik": [1, 1, 2, 2, 2],
            "date": [day(0), day(10), day(0), day(10), day(60)],
        }
    )
    owned = session_owners(bars, holders(("old-hr", 1, 0), ("hta", 2, 0)))
    owners = one_company_per_trade(owned, bars, evidence)
    held = dict(owners.group_by("cik").len().rows())
    assert held == {1: 10, 2: 20}


def test_a_security_no_cover_page_names_as_shares_gives_way_to_one_that_does() -> None:
    # Credit Suisse's shares and a note linked to volatility that SEC's file listed under it, which
    # traded on for two days; the notes of another company, whose cover pages name no shares.
    bars = pl.concat(
        [
            traded("cs", "CS", range(3), 13.0),
            traded("xiv", "XIV", range(5), 90.0, volume=10**6),
            traded("tva", "TVC", range(3), 25.0),
        ]
    )
    owned = session_owners(bars, holders(("cs", 1, 0), ("xiv", 1, 0), ("tva", 2, 0)))
    named = pl.DataFrame({"cik": [1, 1], "symbol": ["CS", "CSGN"]})

    held = company_shares(owned, bars, named)

    days = {
        security: sorted(group.get_column("session").to_list())
        for (security,), group in held.group_by("security")
    }
    assert days["cs"] == days["tva"] == [day(0), day(1), day(2)]
    assert days["xiv"] == [day(3), day(4)]


def test_universe_sizes_dual_class_and_depositary_shares_and_excludes_blank_checks() -> None:
    sessions = pl.concat(
        [
            # Berkshire: a total share count in Class A units, and two classes.
            traded("brka", "BRK.A", range(5), 600_000.0, volume=10),
            traded("brkb", "BRK.B", range(5), 400.0, volume=100_000),
            # TSMC: ordinary shares outstanding, ADSs of five shares each.
            traded("tsm", "TSM", range(5), 200.0, volume=10_000_000),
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
        reported_counts(facts, filings),
        ads_ratio_history(cover_pages),
        program_history(depositary_ratios()),
        filed(1, 2, 3),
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


def filed(*ciks: int, index: int = -30) -> pl.DataFrame:
    return pl.DataFrame(
        {"cik": list(ciks), "known_at": [at(index)] * len(ciks)},
        schema={"cik": pl.Int64, "known_at": pl.Datetime("us", "UTC")},
    )


def depositary_ratios(*rows: tuple[int, int, float | None]) -> pl.DataFrame:
    return pl.DataFrame(
        [{"cik": cik, "accepted_at": at(index), "ratio": ratio} for cik, index, ratio in rows],
        schema={"cik": pl.Int64, "accepted_at": pl.Datetime("us", "UTC"), "ratio": pl.Float64},
    )


def test_a_title_without_a_ratio_takes_the_depositary_program_ratio_or_one() -> None:
    names = {"tsm": 1, "asml": 2, "noah": 3, "abc": 4}
    sessions = pl.concat(
        [
            traded("tsm", "TSM", range(3), 100.0),
            traded("asml", "ASML", range(3), 600.0),
            traded("noah", "NOAH", range(3), 15.0),
            traded("abc", "ABC", range(3), 15.0),
        ]
    )
    owned = sessions.select(
        "security", "session", pl.col("security").replace_strict(names).alias("cik")
    )
    cover_pages = pl.DataFrame(
        {
            "cik": [1, 2, 3, 4],
            "form": ["20-F"] * 4,
            # TSMC titles its ADS "Common Shares"; NOAH's title is cut before its ratio.
            "trading_symbol": ["TSM", "ASML", "NOAH", "ABC"],
            "accepted_at": [at(-10)] * 4,
            "security_title": [
                "Common Shares",
                "Ordinary Shares",
                "American depositary shares, two of which represent",
                "American Depositary Shares",
            ],
        }
    )
    facts = pl.DataFrame(
        {
            "cik": [1, 2, 3, 4],
            "concept": ["EntityCommonStockSharesOutstanding"] * 4,
            "unit": ["shares"] * 4,
            "value": [25.0, 4.0, 60.0, 10.0],
            "period_end": [day(-20)] * 4,
            "accession": ["a1", "a2", "a3", "a4"],
            "filed": [day(-20)] * 4,
        }
    )
    filings = pl.DataFrame(
        {"accession": ["a1", "a2", "a3", "a4"], "accepted_at": [at(-20)] * 4},
        schema={"accession": pl.String, "accepted_at": pl.Datetime("us", "UTC")},
    )
    sic = pl.DataFrame(
        {"cik": [1, 2, 3, 4], "known_at": [at(-100)] * 4, "sic": ["3674", "3559", "6282", "1000"]},
        schema={"cik": pl.Int64, "known_at": pl.Datetime("us", "UTC"), "sic": pl.String},
    )
    universe = build_universe(
        sessions,
        owned,
        sic,
        reported_counts(facts, filings),
        ads_ratio_history(cover_pages),
        # TSMC's 2007 amendment states five shares per ADS; NOAH's program states none readably.
        program_history(depositary_ratios((1, -4000, 5.0), (3, -3000, None))),
        filed(1, 2, 3, 4),
        investment_companies=set(),
    )
    ratios = dict(universe.filter(pl.col("session") == day(2)).select("cik", "ads_ratio").rows())

    assert ratios == {1: 5.0, 2: 1.0, 3: None, 4: None}


def test_a_company_that_stopped_filing_leaves_the_universe() -> None:
    # SunGard's SDS kept trading as a ProShares fund after SunGard's last filing.
    sessions = traded("sds", "SDS", range(0, 900, 100), 20.0)
    owned = sessions.select("security", "session", pl.lit(1, pl.Int64).alias("cik"))
    sic = pl.DataFrame(
        {"cik": [1], "known_at": [at(-100)], "sic": ["7374"]},
        schema={"cik": pl.Int64, "known_at": pl.Datetime("us", "UTC"), "sic": pl.String},
    )
    empty_titles = ads_ratio_history(
        pl.DataFrame(
            schema={
                "cik": pl.Int64,
                "form": pl.String,
                "trading_symbol": pl.String,
                "accepted_at": pl.Datetime("us", "UTC"),
                "security_title": pl.String,
            }
        )
    )
    counts = pl.DataFrame(
        schema={
            "cik": pl.Int64,
            "known_at": pl.Datetime("us", "UTC"),
            "counts": pl.List(pl.Float64),
        }
    )
    universe = build_universe(
        sessions,
        owned,
        sic,
        counts,
        empty_titles,
        program_history(depositary_ratios()),
        filed(1, index=-10),
        investment_companies=set(),
    )
    exclusions = dict(universe.select("session", "exclusion").rows())

    assert exclusions[day(300)] is None
    assert exclusions[day(400)] == "not_filing"
