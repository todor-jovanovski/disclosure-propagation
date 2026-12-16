from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.documents import Block
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.steps.disclosures import (
    DISCLOSURE_SCREENS,
    DOCUMENTS_SCHEMA,
    INDEX_TYPE,
    corpus_disclosures,
    disclosure_blocks,
    earnings_release_date,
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


def context_with_documents(
    tmp_path: Path, accepted_at: datetime, *documents: tuple[str, str, bytes]
) -> Context:
    """A store holding one 8-K's index page and `documents` (name, type, content), as "a"."""
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    rows = []
    for sequence, (name, kind, content) in enumerate(
        (("a-index.htm", INDEX_TYPE, INDEX.encode()), *documents)
    ):
        stored = context.raw.put_bytes(source="sec", key=f"a/{name}", url="u", content=content)
        rows.append(
            {"cik": 1140859, "accession": "a", "form": "8-K", "accepted_at": accepted_at,
             "sequence": sequence, "document": name, "type": kind, "description": None,
             "size": len(content), "sha256": stored.sha256}
        )  # fmt: skip
    documents_frame = pl.DataFrame(rows, schema=DOCUMENTS_SCHEMA)
    context.tables.write("disclosure_documents", "a", documents_frame, "x")
    return context


def test_the_filer_is_named_as_of_the_filing_and_its_index_page_is_no_content(
    tmp_path: Path,
) -> None:
    body = b"<html><body><p>Item 5.02 Departure of Certain Officers.</p></body></html>"
    context = context_with_documents(
        tmp_path, datetime(2021, 8, 18, tzinfo=UTC), ("body.htm", "8-K", body)
    )

    # SEC's current data calls this company Cencora, the name it took in 2023.
    assert filer_name(context, "a", 1140859) == "AMERISOURCEBERGEN CORP"
    assert [description for description, _ in disclosure_blocks(context, "a")] == ["8-K"]


def blocks(*texts: str) -> list[Block]:
    return [Block(text) for text in texts]


MAY_3 = date(2022, 5, 3)


@pytest.mark.parametrize(
    ("body", "releases", "expected"),
    [
        # AMD's 8-K reports a credit agreement of 29 April, which its cover dates it by.
        (
            blocks(
                "Item 1.01 Entry into a Material Definitive Agreement.",
                "On April 29, 2022, the Company entered into a credit agreement.",
                "Item 2.02 Results of Operations and Financial Condition.",
                "On May 3, 2022, the Company announced its results of operations for its first "
                "quarter ended March 26, 2022 in a press release attached as Exhibit 99.1.",
                "Item 9.01 Financial Statements and Exhibits.",
            ),
            [],
            MAY_3,
        ),
        # Released before it was filed; the period's end is outside the ten days.
        (
            blocks(
                "Item 2.02. | Results of Operations and Financial Condition.",
                "The Company issued a press release on May 2, 2022 reporting its results for "
                "the quarter ended March 31, 2022.",
            ),
            [],
            date(2022, 5, 2),
        ),
        # A paragraph that names no release is passed over, as Super Micro's relisting.
        (
            blocks(
                "ITEM 2.02Results of Operations and Financial Condition",
                "On April 29, 2022, the Company's stock was approved for relisting.",
                "A copy of the press release issued on May 3rd, 2022 is furnished herewith.",
            ),
            [],
            MAY_3,
        ),
        # Combined headings share one paragraph; a table of contents names the item first.
        (
            blocks(
                "Item 2.02 Results of Operations and Financial Condition | 2",
                "Item 9.01 Financial Statements and Exhibits | 3",
                "Item 2.02. Results of Operations and Financial Condition",
                "Item 7.01. Regulation FD Disclosure",
                "On 3 May 2022, the Company issued a press release.",
            ),
            [],
            MAY_3,
        ),
        # Item 2.02 refers elsewhere, so the press release's dateline dates it.
        (
            blocks(
                "Item 2.02 Results of Operations and Financial Condition.",
                "See Item 7.01.",
            ),
            ["Exhibit 99.1 TULSA, Okla., May 2, 2022 -- ClearSign today provided an update"],
            date(2022, 5, 2),
        ),
        # A date after acceptance is an embargoed release's, which acceptance times.
        (
            blocks(
                "Item 2.02 Results of Operations and Financial Condition",
                "On May 4, 2022, TriCo Bancshares announced its results.",
            ),
            [],
            None,
        ),
        # Without Item 2.02 the 8-K furnishes no results, whatever its exhibits say.
        (
            blocks("Item 5.02 Departure of Certain Officers."),
            ["NEW YORK, May 2, 2022 - The Company announced that its CFO resigned."],
            None,
        ),
    ],
)
def test_an_8ks_release_date_is_what_its_item_202_or_press_release_states(
    body: list[Block], releases: list[str], expected: date | None
) -> None:
    assert earnings_release_date(body, releases, MAY_3) == expected


def test_an_8ks_screen_records_the_release_date_of_its_results(tmp_path: Path) -> None:
    body = (
        b"<html><body><p>Item 1.01 Entry into a Material Definitive Agreement.</p>"
        b"<p>On April 29, 2022, the Company entered into a credit agreement.</p>"
        b"<p>Item 2.02 Results of Operations and Financial Condition.</p>"
        b"<p>On May 3, 2022, the Company issued a press release announcing its results.</p>"
        b"</body></html>"
    )
    release = b"<html><body><p>SANTA CLARA, Calif., May 03, 2022 -- AMD today</p></body></html>"
    # Accepted at 16:11 Eastern on 3 May.
    context = context_with_documents(
        tmp_path,
        datetime(2022, 5, 3, 20, 11, tzinfo=UTC),
        ("body.htm", "8-K", body),
        ("pr.htm", "EX-99.1", release),
    )

    row = DISCLOSURE_SCREENS.compute(context, "a").row(0, named=True)

    assert (row["screen"], row["stated_date"]) == ("officer_change", MAY_3)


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
