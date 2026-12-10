from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.steps.disclosures import (
    DOCUMENTS_SCHEMA,
    INDEX_TYPE,
    corpus_disclosures,
    disclosure_blocks,
    filer_name,
    screen,
    stated_date,
    wanted,
)
from disprop.tables import Tables

INDEX = """
<div class="companyInfo">
  <span class="companyName">AMERISOURCEBERGEN CORP (Filer)
 <acronym title="Central Index Key">CIK</acronym>:
 <a href="/cgi-bin/browse-edgar?CIK=0001140859&amp;action=getcompany">0001140859</a></span>
</div>
"""


def test_documents_are_the_body_and_press_releases_or_every_6k_exhibit() -> None:
    assert wanted("8-K", "8-K", "a.htm")
    assert wanted("8-K", "EX-99.1", "pr.htm")
    assert not wanted("8-K", "EX-10.1", "contract.htm")
    assert wanted("6-K", "EX-1", "release.htm")
    assert not wanted("6-K", "EX-101.INS", "x.htm")
    assert not wanted("6-K", "GRAPHIC", "logo.jpg")


def test_the_filer_is_named_as_of_the_filing_and_its_index_page_is_no_content(
    tmp_path: Path,
) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    body = b"<html><body><p>Item 5.02 Departure of Certain Officers.</p></body></html>"
    rows = []
    for sequence, name, kind, content in (
        (0, "a-index.htm", INDEX_TYPE, INDEX.encode()),
        (1, "body.htm", "8-K", body),
    ):
        stored = context.raw.put_bytes(source="sec", key=f"a/{name}", url="u", content=content)
        rows.append(
            {"cik": 1140859, "accession": "a", "form": "8-K",
             "accepted_at": datetime(2021, 8, 18, tzinfo=UTC), "sequence": sequence,
             "document": name, "type": kind, "description": None, "size": len(content),
             "sha256": stored.sha256}
        )  # fmt: skip
    documents = pl.DataFrame(rows, schema=DOCUMENTS_SCHEMA)
    context.tables.write("disclosure_documents", "a", documents, "x")

    # SEC's current data calls this company Cencora, the name it took in 2023.
    assert filer_name(context, "a", 1140859) == "AMERISOURCEBERGEN CORP"
    assert [description for description, _ in disclosure_blocks(context, "a")] == ["8-K"]


def test_screens_keep_candidate_earnings_events_and_officer_changes() -> None:
    release = "TSMC Reports Fourth Quarter EPS of NT$11.41. Net revenue rose 42.8%."
    assert screen("6-K", release)[:2] == ("earnings_event", True)
    monthly = "TSMC February 2022 Revenue Report. Revenue for February 2022 was NT$146.93 billion."
    assert screen("6-K", monthly)[:2] == ("earnings_event", True)
    for deliveries in (
        "NIO delivered 9,985 vehicles in March 2022, up 39.3% year-over-year.",
        "Li Auto Inc. March 2022 Delivery Update",
        "XPeng Reports Vehicle Delivery Results for March 2022",
    ):
        assert screen("6-K", deliveries)[1] is True
    guidance = "The company raised its outlook and now expects revenue growth of 10%."
    assert screen("6-K", guidance)[1] is True
    dividend = "The Board of Directors approved a cash dividend of NT$2.75 per share."
    assert screen("6-K", dividend)[1] is False
    departure = "On May 1, John Doe resigned as Chief Financial Officer."
    assert screen("8-K", departure) == ("officer_change", True, ["chief financial officer"])
    director = "The Board elected Jane Roe as a director, effective May 1."
    assert screen("8-K", director)[1] is False


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "TSMC February 2022 Revenue Report HSINCHU, Taiwan, R.O.C. \u2013 March 10, 2022 - "
            "TSMC (TWSE: 2330, NYSE: TSM) today announced",
            date(2022, 3, 10),
        ),
        ("AURORA, Ontario, Nov. 4, 2022 /PRNewswire/ - Magna International", date(2022, 11, 4)),
        (
            "SAN JOSE, Calif. \u2013 January 18, 2023 (BUSINESS WIRE) -- Supermicro",
            date(2023, 1, 18),
        ),
        ("Veldhoven, the Netherlands, 18 January 2023 \u2013 ASML", date(2023, 1, 18)),
        # A cover page's month, its signature date and a table cell are not datelines.
        ("Common Shares [issued: 300,614,178; December 31, 2020 \u2013 300,527,416]", None),
        ("For the month of March 2022 ... Date: March 10, 2022\nBy: /s/ Wendell Huang", None),
        # An impossible date is skipped for the next dateline.
        (
            "Somewhere, September 31, 2022 - typo. Later, October 3, 2022 - the release",
            date(2022, 10, 3),
        ),
    ],
)
def test_a_6ks_stated_date_comes_from_its_releases_dateline(
    text: str, expected: date | None
) -> None:
    assert stated_date(text) == expected


def test_the_development_corpus_holds_the_sample_disclosures_from_the_year_before() -> None:
    def at(year: int) -> datetime:
        return datetime(year, 5, 1, tzinfo=UTC)

    events = pl.DataFrame(
        {
            "cik": [320193, 320193, 999],
            "accession": ["e1", "e2", "e3"],
            "accepted_at": [at(2020), at(2019), at(2021)],
            "event_class": ["earnings"] * 3,
            "needs_classification": [False] * 3,
            "items": [["2.02", "9.01"]] * 3,
        }
    )
    filings = pl.DataFrame(
        {
            "cik": [1046179, 1046179],
            "accession": ["k1", "q1"],
            "form": ["6-K", "10-Q"],
            "accepted_at": [at(2022), at(2022)],
        }
    )

    disclosures = corpus_disclosures(events, filings, "development", None)

    assert disclosures.select("accession", "form", "items").rows() == [
        ("e1", "8-K", ["2.02", "9.01"]),
        ("k1", "6-K", None),
    ]
