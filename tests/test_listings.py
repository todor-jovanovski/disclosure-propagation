from datetime import UTC, date, datetime

import polars as pl
import pytest

from disprop.steps.listings import (
    ARCHIVED_TICKERS_SCHEMA,
    build_listings,
    co_registrants,
    cover_symbols,
    is_common_equity,
    is_notes_title,
    named_shares,
    normalize_symbol,
    sightings,
    without_co_registrants,
)
from disprop.steps.sec import COMPANIES_SCHEMA, COVER_PAGES_SCHEMA
from disprop.steps.stated_tickers import STATED_TICKERS_SCHEMA

# Broadcom Ltd's annual report, the only source of its symbol.
STATED = pl.DataFrame(
    [
        {
            "cik": 1649338,
            "accession": "0001649338-16-000100",
            "accepted_at": datetime(2016, 12, 23, tzinfo=UTC),
            "symbol": "AVGO",
            "quote": "under the trading symbol AVGO",
        }
    ],
    schema=STATED_TICKERS_SCHEMA,
)


@pytest.mark.parametrize(
    ("symbol", "title", "siblings", "expected"),
    [
        ("AAPL", "Common Stock, $0.00001 par value per share", set(), True),
        ("AAPL25", "1.000% Notes due 2025", set(), False),
        ("GOOGL", "Class A Common Stock", set(), True),
        ("BRK.B", None, set(), True),
        ("BAC.PL", None, set(), False),
        (
            "BAC",
            "Depositary Shares, each representing a 1/1,000th interest in a share of "
            "Series L Preferred Stock",
            set(),
            False,
        ),
        ("EPD", "Common Units representing limited partner interests", set(), True),
        ("ABCDW", None, {"ABCD", "ABCDW"}, False),
        ("ABCDW", None, {"ABCDW"}, True),
        # Double-W warrants and a preferred series of a three-letter company.
        ("GIWWW", None, {"GIW", "GIWWW"}, False),
        ("NFEGP", None, {"NFE", "NFEGP"}, False),
        # Share classes extend their siblings with other letters.
        ("GOOGL", None, {"GOOG", "GOOGL"}, True),
        ("FOXA", None, {"FOX", "FOXA"}, True),
        ("TSM", "American Depositary Shares, each representing five ordinary shares", set(), True),
        ("XYZ.WS", None, set(), False),
        # Exchange-traded notes a bank lists on its own cover page.
        ("FNGU", "MicroSectors FANG+ 3X Leveraged ETNs", {"BMO", "FNGU"}, False),
        ("SHLD", None, set(), True),
    ],
)
def test_is_common_equity(
    symbol: str, title: str | None, siblings: set[str], expected: bool
) -> None:
    assert is_common_equity(symbol, title, siblings) is expected


def test_normalize_symbol_uses_dots_for_share_classes() -> None:
    assert normalize_symbol(" brk-b ") == "BRK.B"
    assert normalize_symbol("BF/A") == "BF.A"


def test_listings_span_the_observations_of_each_common_equity_symbol() -> None:
    def cover(symbol: str, year: int, title: str | None = None) -> dict:
        return {
            "cik": 1326801,
            "accession": f"a-{year}-{symbol}",
            "form": "10-K",
            "accepted_at": datetime(year, 1, 30, tzinfo=UTC),
            "section": None,
            "security_title": title,
            "trading_symbol": symbol,
            "exchange": "NASDAQ" if year >= 2020 else None,
        }

    cover_pages = pl.DataFrame(
        [
            cover("FB", 2015),
            cover("FB", 2021),
            cover("META", 2023),
            cover("META", 2024, "Class A Common Stock"),
            # A filer that tags its notes with its share symbol keeps the share.
            cover("META", 2024, "4.45% Notes due 2052"),
            cover("METAN", 2023, "Notes"),
        ],
        schema=COVER_PAGES_SCHEMA,
    )
    companies = pl.DataFrame(
        [
            {
                "cik": 1326801,
                "name": "Meta Platforms, Inc.",
                "entity_type": "operating",
                "sic": "7370",
                "sic_description": None,
                "filer_category": None,
                "fiscal_year_end": "1231",
                "state_of_incorporation": "DE",
                "tickers": ["META"],
                "exchanges": ["Nasdaq"],
                "former_names": [],
            }
        ],
        schema=COMPANIES_SCHEMA,
    )
    archived = pl.DataFrame(
        [
            {
                "captured_at": datetime(2018, 3, 1, tzinfo=UTC),
                "cik": 1326801,
                "ticker": "FB",
                "title": "Facebook Inc",
            },
            {
                "captured_at": datetime(2018, 3, 1, tzinfo=UTC),
                "cik": 1,
                "ticker": "GONE",
                "title": "Delisted Inc",
            },
        ],
        schema=ARCHIVED_TICKERS_SCHEMA,
    )
    snapshot = datetime(2026, 12, 5, tzinfo=UTC)
    no_pairs = pl.DataFrame(schema={"cik": pl.Int64, "other": pl.Int64})
    observed = sightings(cover_pages, archived, companies, snapshot, no_pairs)
    built = build_listings(observed, STATED, cover_pages, archived, snapshot)
    listings = {row["symbol"]: row for row in built.iter_rows(named=True)}
    assert set(listings) == {"FB", "META", "GONE", "AVGO"}
    assert listings["GONE"]["from_archive"] and not listings["GONE"]["from_current"]
    assert listings["FB"]["observations"] == 3
    assert listings["FB"]["first_seen"] == datetime(2015, 1, 30, tzinfo=UTC)
    assert listings["FB"]["last_seen"] == datetime(2021, 1, 30, tzinfo=UTC)
    assert listings["FB"]["exchange"] == "NASDAQ"
    assert listings["META"]["last_seen"] == snapshot
    assert listings["META"]["observations"] == 3
    assert listings["META"]["from_cover_pages"] and listings["META"]["from_current"]
    assert not listings["FB"]["from_current"]
    # A symbol is resolved at a date it was reliably the company's: the stale 2018 capture of SEC's
    # ticker file is used only for a symbol seen nowhere else.
    assert (listings["FB"]["valid_on"], listings["FB"]["valid_on_basis"]) == (
        date(2021, 1, 30),
        "cover_page",
    )
    assert (listings["META"]["valid_on"], listings["META"]["valid_on_basis"]) == (
        date(2026, 12, 5),
        "ticker_file",
    )
    assert (listings["GONE"]["valid_on"], listings["GONE"]["valid_on_basis"]) == (
        date(2018, 3, 1),
        "stale_ticker_file",
    )
    # A symbol that only an annual report states is its company's when it is filed.
    assert listings["AVGO"]["from_reports"] and not listings["AVGO"]["from_cover_pages"]
    assert (listings["AVGO"]["valid_on"], listings["AVGO"]["valid_on_basis"]) == (
        date(2016, 12, 23),
        "annual_report",
    )
    # A symbol's end is seen at the first observation lacking it: FB's at the next cover page;
    # GONE's only at the snapshot, since a stale capture of the ticker file shows no end.
    assert listings["FB"]["ended_at"] == datetime(2023, 1, 30, tzinfo=UTC)
    assert listings["GONE"]["ended_at"] == snapshot
    assert listings["META"]["ended_at"] is None


def test_a_symbol_ends_at_the_first_maintained_capture_after_its_last_sighting() -> None:
    def capture(day: datetime, ticker: str) -> dict:
        return {"captured_at": day, "cik": 7, "ticker": ticker, "title": "Widget Inc"}

    archived = pl.DataFrame(
        [
            capture(datetime(2021, 5, 2, tzinfo=UTC), "WID"),
            capture(datetime(2021, 6, 3, tzinfo=UTC), "WDGT"),
        ],
        schema=ARCHIVED_TICKERS_SCHEMA,
    )
    companies = pl.DataFrame(schema=COMPANIES_SCHEMA)
    snapshot = datetime(2026, 12, 5, tzinfo=UTC)
    no_pairs = pl.DataFrame(schema={"cik": pl.Int64, "other": pl.Int64})
    cover_pages = pl.DataFrame(schema=COVER_PAGES_SCHEMA)

    observed = sightings(cover_pages, archived, companies, snapshot, no_pairs)
    built = build_listings(observed, STATED, cover_pages, archived, snapshot)

    ends = dict(built.select("symbol", "ended_at").iter_rows())
    assert ends["WID"] == datetime(2021, 6, 3, tzinfo=UTC) and ends["WDGT"] == snapshot


def test_cover_symbols_are_split_and_only_shares_are_named() -> None:
    def cover(cik: int, symbol: str, title: str | None = None) -> dict:
        return {"cik": cik, "trading_symbol": symbol, "security_title": title,
                "accepted_at": datetime(2018, 2, 16, tzinfo=UTC)}  # fmt: skip

    cover_pages = pl.DataFrame(
        [
            cover(1, "SHP, SHPG"),
            cover(2, "QVCGA", "Series A Common Stock"),
            cover(2, "QVCGP", "8.0% Series A Cumulative Redeemable Preferred Stock"),
            # A foreign company's main listing can be depositary shares of its preferred shares.
            cover(3, "CIG", "American Depositary Shares, each representing one Preferred Share"),
        ],
        schema_overrides={"security_title": pl.String},
    )
    assert sorted(cover_symbols(cover_pages).select("cik", "symbol").rows()) == [
        (1, "SHP"), (1, "SHPG"), (2, "QVCGA"), (2, "QVCGP"), (3, "CIG"),
    ]  # fmt: skip
    assert sorted(named_shares(cover_pages).rows()) == [
        (1, "SHP"), (1, "SHPG"), (2, "QVCGA"), (3, "CIG"),
    ]  # fmt: skip


def test_a_co_registrant_does_not_list_what_the_ticker_file_gives_another() -> None:
    # Entergy (1) and its subsidiary (2) file one report whose cover page does not say whose ETR
    # and EAI are; SEC's ticker file maps ETR to Entergy and EAI to the subsidiary, and XYZ to no
    # one.
    observed = pl.DataFrame(
        [
            (cik, symbol, "cover") for cik in (1, 2) for symbol in ("ETR", "EAI", "XYZ")
        ] + [(1, "ETR", "archive"), (2, "EAI", "current")],
        schema={"cik": pl.Int64, "symbol": pl.String, "source": pl.String},
        orient="row",
    )  # fmt: skip
    pairs = co_registrants(
        pl.DataFrame(
            {"accession": ["k", "k", "q"], "cik": [1, 2, 3], "form": ["10-K", "10-K", "10-Q"]}
        )
    )
    kept = without_co_registrants(observed, pairs)
    assert sorted(kept.filter(pl.col("source") == "cover").select("cik", "symbol").rows()) == [
        (1, "ETR"),
        (1, "XYZ"),
        (2, "EAI"),
        (2, "XYZ"),
    ]
    assert kept.filter(pl.col("source") != "cover").height == 2


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("MicroSectors FANG+ 3X Leveraged ETNs", True),
        ("Credit Suisse X-Links Crude Oil Shares Covered Call ETNs due April 24, 2037", True),
        ("2.125% Notes due 2021", True),
        ("Mortgage Bonds, 4.875% Series due September 2066", True),
        ("7 5/8% Senior Debentures due 2025", True),
        ("Common Shares, par value $0.01 per share and 8.30% Senior Notes due 2022", False),
        ("Common Stock, $0.00001 par value per share", False),
        (
            "Depositary Shares, each representing a 1/1,000th interest in a share of "
            "6.5% Preferred Stock",
            False,
        ),
        ("Class A", False),
    ],
)
def test_is_notes_title(title: str, expected: bool) -> None:
    assert is_notes_title(title) is expected
