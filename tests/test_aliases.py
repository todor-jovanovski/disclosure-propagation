from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import polars as pl

from disprop.steps.aliases import (
    ALIASES_SCHEMA,
    aliases_as_of,
    listing_spans,
    name_aliases,
    ticker_aliases,
)
from disprop.tables import Tables


def test_a_ticker_still_listed_stays_valid_and_a_gone_one_ends_when_its_end_is_seen() -> None:
    first, snapshot = datetime(2019, 1, 1, tzinfo=UTC), datetime(2026, 12, 5, tzinfo=UTC)
    switched, seen_gone = datetime(2022, 6, 1, tzinfo=UTC), datetime(2022, 7, 3, tzinfo=UTC)
    listings = pl.DataFrame(
        {
            "cik": [1, 1],
            "symbol": ["FB", "META"],
            "first_seen": [first, switched],
            "last_seen": [switched, snapshot],
            "from_current": [False, True],
            "ended_at": [seen_gone, None],
        }
    )
    aliases = {row["name"]: row for row in ticker_aliases(listings).iter_rows(named=True)}
    # Not at its last sighting, which nothing showed to be the last until a later observation.
    assert aliases["FB"]["valid_to"] == seen_gone
    # Open-ended, so a filing accepted after the snapshot still masks and finds it.
    assert aliases["META"]["valid_to"] is None
    assert aliases["META"]["known_at"] == switched


def utc(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def company(
    name: str,
    former: list[tuple[str, date, date]],
    first: date | None,
    sic: str | None = "3674",
) -> dict[str, Any]:
    return {
        "cik": 1,
        "name": name,
        "sic": sic,
        "first_filed": first,
        "former_names": [
            {"name": former_name, "valid_from": start, "valid_to": end}
            for former_name, start, end in former
        ],
    }


COMPANIES_SCHEMA = {
    "cik": pl.Int64(),
    "name": pl.String(),
    "sic": pl.String(),
    "first_filed": pl.Date(),
    "former_names": pl.List(
        pl.Struct({"name": pl.String(), "valid_from": pl.Date(), "valid_to": pl.Date()})
    ),
}


def aliases(companies: list[dict[str, Any]], spans: dict[int, Any]) -> pl.DataFrame:
    frame = pl.DataFrame(companies, schema=COMPANIES_SCHEMA)
    return pl.DataFrame(name_aliases(frame, spans), schema=ALIASES_SCHEMA)


def test_names_are_known_from_the_first_filing_and_follow_one_another() -> None:
    renamed = company(
        "Meta Platforms, Inc.",
        [("Facebook Inc", date(2005, 5, 6), date(2021, 10, 27))],
        date(2004, 9, 1),
    )
    rows = aliases([renamed], {}).filter(pl.col("kind") == "name")
    assert rows.select("key", "valid_from", "valid_to", "known_at").rows() == [
        ("facebook", utc(2004, 9, 1), utc(2021, 10, 27), utc(2004, 9, 1)),
        ("meta platforms", utc(2021, 10, 27), None, utc(2021, 10, 27)),
    ]


def test_a_rename_leaves_what_earlier_filings_saw_unchanged(tmp_path: Path) -> None:
    listed = {1: (utc(2012, 5, 18), None)}
    before = company("Alpha Beta Inc", [], date(2004, 9, 1))
    after = company(
        "Gamma Delta Inc",
        [("Alpha Beta Inc", date(2005, 5, 6), date(2021, 10, 27))],
        date(2004, 9, 1),
    )
    tables = Tables(tmp_path)
    views = []
    for state in (before, after):
        tables.write("aliases", "all", aliases([state], listed), "x")
        views.append(
            [
                tables.select("aliases", aliases_as_of(moment)).rows()
                for moment in (utc(2010), utc(2021, 2))
            ]
        )
    assert views[0] == views[1]
    assert [row[2:4] for row in views[1][1]] == [
        ("alpha beta", "name"),
        ("ab", "acronym"),
        ("alpha", "first_word"),
    ]
    later = tables.select("aliases", aliases_as_of(utc(2022))).select("key", "kind", "valid_to")
    assert later.rows() == [
        ("alpha beta", "name", utc(2021, 10, 27)),
        ("ab", "acronym", utc(2021, 10, 27)),
        ("alpha", "first_word", utc(2021, 10, 27)),
        ("gamma delta", "name", None),
        ("gd", "acronym", None),
        ("gamma", "first_word", None),
    ]


def test_acronyms_and_first_words_hold_while_the_company_is_listed() -> None:
    spans = listing_spans(
        pl.DataFrame(
            {
                "cik": [1, 1, 2],
                "first_seen": [utc(2016), utc(2018), utc(2019)],
                "last_seen": [utc(2017), utc(2020), utc(2026)],
                "from_current": [False, False, True],
                "ended_at": [utc(2017, 2), utc(2020, 7), None],
            }
        )
    )
    # Listed until its last ticker's end was seen, not its last sighting.
    assert spans == {1: (utc(2016), utc(2020, 7)), 2: (utc(2019), None)}
    gone = company("Advanced Widget Corp", [], date(2001, 3, 1))
    rows = aliases([gone], spans).filter(pl.col("kind").is_in(["acronym", "first_word"]))
    assert rows.select("key", "kind", "valid_from", "valid_to", "known_at").rows() == [
        ("aw", "acronym", utc(2016), utc(2020, 7), utc(2016)),
        ("advanced", "first_word", utc(2016), utc(2020, 7), utc(2016)),
    ]
    assert aliases([gone], {}).filter(pl.col("kind") != "name").is_empty()
    # A fund has no industry code.
    fund = company("Advanced Widget Income Fund", [], date(2001, 3, 1), None)
    assert aliases([fund], spans).filter(pl.col("kind") == "first_word").is_empty()
