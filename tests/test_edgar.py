import gzip
import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import orjson
import pytest

from disprop.sources import edgar


def columns(*filings: dict) -> dict:
    keys = [
        "accessionNumber",
        "filingDate",
        "reportDate",
        "acceptanceDateTime",
        "form",
        "items",
        "primaryDocument",
        "primaryDocDescription",
        "size",
        "isXBRL",
        "isInlineXBRL",
    ]
    return {key: [filing.get(key, "") for filing in filings] for key in keys}


EARNINGS = {
    "accessionNumber": "0000320193-26-000020",
    "filingDate": "2026-11-02",
    "acceptanceDateTime": "2026-11-02T21:30:23.000Z",
    "form": "8-K",
    "items": "2.02,9.01",
    "primaryDocument": "aapl-20261102.htm",
    "size": 1000,
    "isXBRL": 1,
    "isInlineXBRL": 1,
}
INSIDER = {**EARNINGS, "accessionNumber": "0000320193-26-000021", "form": "4", "items": ""}
OLD_ANNUAL = {
    **EARNINGS,
    "accessionNumber": "0000320193-14-000001",
    "filingDate": "2014-10-27",
    "acceptanceDateTime": "2014-10-27T20:00:00.000Z",
    "form": "10-K",
    "items": "",
}
ANNUAL = {
    **OLD_ANNUAL,
    "accessionNumber": "0000320193-16-000001",
    "filingDate": "2016-10-26",
    "acceptanceDateTime": "2016-10-26T20:00:00.000Z",
    "reportDate": "2016-09-24",
}


def write_archive(path: Path) -> Path:
    main = {
        "cik": "320193",
        "name": "Apple Inc.",
        "entityType": "operating",
        "sic": "3571",
        "tickers": ["AAPL"],
        "exchanges": ["Nasdaq"],
        "formerNames": [
            {
                "name": "APPLE COMPUTER INC",
                "from": "1994-01-26T00:00:00.000Z",
                "to": "2007-01-04T00:00:00.000Z",
            }
        ],
        "filings": {"recent": columns(EARNINGS, INSIDER), "files": []},
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("CIK0000320193.json", orjson.dumps(main))
        archive.writestr(
            "CIK0000320193-submissions-001.json", orjson.dumps(columns(ANNUAL, OLD_ANNUAL))
        )
        archive.writestr("CIK0000000001.json", orjson.dumps({"name": "A Person", "filings": {}}))
    return path


def test_documents_carry_cik_and_kind_and_can_be_filtered_before_parsing(tmp_path: Path) -> None:
    archive = write_archive(tmp_path / "submissions.zip")
    found = [(cik, is_main) for cik, is_main, _ in edgar.iter_submission_documents(archive)]
    assert sorted(found) == [(1, True), (320193, False), (320193, True)]
    main_only = edgar.iter_submission_documents(archive, main_only=True, ciks={320193})
    assert [(cik, is_main) for cik, is_main, _ in main_only] == [(320193, True)]


def test_filing_rows_keep_project_forms_from_2015_with_utc_acceptance(tmp_path: Path) -> None:
    archive = write_archive(tmp_path / "submissions.zip")
    rows = [
        row
        for cik, is_main, document in edgar.iter_submission_documents(archive)
        for row in edgar.filing_rows(cik, edgar.filing_columns(document, is_main))
    ]
    by_accession = {row["accession"]: row for row in rows}
    assert set(by_accession) == {"0000320193-26-000020", "0000320193-16-000001"}
    earnings = by_accession["0000320193-26-000020"]
    assert earnings["items"] == ["2.02", "9.01"]
    assert earnings["accepted_at"] == datetime(2026, 11, 2, 21, 30, 23, tzinfo=UTC)
    assert earnings["report_date"] is None
    assert by_accession["0000320193-16-000001"]["report_date"] == date(2016, 9, 24)


def test_company_row_keeps_dated_former_names() -> None:
    row = edgar.company_row(
        320193,
        {
            "name": "Apple Inc.",
            "sic": "3571",
            "tickers": ["AAPL"],
            "exchanges": [None],
            "formerNames": [{"name": "APPLE COMPUTER INC", "from": "1994-01-26T00:00:00.000Z"}],
        },
    )
    assert row["former_names"] == [
        {"name": "APPLE COMPUTER INC", "valid_from": date(1994, 1, 26), "valid_to": None}
    ]
    assert row["exchanges"] == [None]
    assert row["entity_type"] is None
    assert row["first_filed"] is None


def test_the_first_filing_is_the_oldest_of_the_recent_filings_and_the_older_pages() -> None:
    document = {
        "filings": {
            "recent": {"filingDate": ["2026-11-23", "2018-02-23"]},
            "files": [
                {"name": "CIK0000002488-submissions-001.json", "filingFrom": "2003-11-04"},
                {"name": "CIK0000002488-submissions-002.json", "filingFrom": "1994-01-27"},
            ],
        }
    }
    assert edgar.first_filed(document) == date(1994, 1, 27)
    assert edgar.first_filed({"filings": {"recent": {"filingDate": ["2021-03-01"]}}}) == date(
        2021, 3, 1
    )


def report_row(concept: str, *values: str, row_class: str = "ro", label: str = "label") -> str:
    link = (
        f'<td class="pl"><a class="a" onclick="Show.showAR( this, \'defref_{concept}\', window );">'
        f"{label}</a></td>"
    )
    cells = "".join(f'<td class="text">{value}<span></span></td>' for value in values)
    return f'<tr class="{row_class}">{link}{cells}</tr>'


def test_cover_page_sections_pair_each_symbol_with_its_exchange_and_title() -> None:
    html = (
        "<table class='report'><tr><th>Cover</th></tr>"
        + report_row("dei_EntityRegistrantName", "Alphabet Inc.", "&#160;")
        + report_row(
            "us-gaap_StatementClassOfStockAxis=us-gaap_CommonClassAMember", "&#160;", row_class="rh"
        )
        + report_row("dei_Security12bTitle", "Class&#160;A Common Stock", "&#160;")
        + report_row("dei_TradingSymbol", "GOOGL", "&#160;")
        + report_row("dei_SecurityExchangeName", "NASDAQ", "&#160;")
        + report_row(
            "us-gaap_StatementClassOfStockAxis=goog_CapitalClassCMember", "&#160;", row_class="rh"
        )
        + report_row("dei_Security12bTitle", "Class C Capital Stock", "&#160;")
        + report_row("dei_TradingSymbol", "&#160;", "goog")
        + report_row("dei_SecurityExchangeName", "NASDAQ", "&#160;")
        + "</table>"
    )
    assert edgar.parse_cover_page(html) == [
        {
            "section": "us-gaap_StatementClassOfStockAxis=us-gaap_CommonClassAMember",
            "security_title": "Class A Common Stock",
            "trading_symbol": "GOOGL",
            "exchange": "NASDAQ",
            "registrant_cik": None,
        },
        {
            "section": "us-gaap_StatementClassOfStockAxis=goog_CapitalClassCMember",
            "security_title": "Class C Capital Stock",
            "trading_symbol": "GOOG",
            "exchange": "NASDAQ",
            "registrant_cik": None,
        },
    ]


def test_a_combined_report_attributes_each_security_to_its_registrant() -> None:
    # A REIT and its operating partnership: the REIT's common stock under a class of stock, which
    # does not say whose it is, and the partnership's two notes under its entity member, one
    # section per note.
    partnership = "dei_LegalEntityAxis=pld_PrologisLimitedPartnershipMember"
    html = (
        "<table>"
        + report_row("dei_EntityRegistrantName", "Prologis, Inc.")
        + report_row("dei_EntityCentralIndexKey", "0001045609")
        + report_row("us-gaap_StatementClassOfStockAxis=us-gaap_CommonStockMember", "&#160;",
                     row_class="rh", label="Common Stock [Member]")
        + report_row("dei_TradingSymbol", "PLD")
        + report_row(partnership, "&#160;", row_class="rh", label="Prologis LP [Member]")
        + report_row("dei_EntityCentralIndexKey", "0001045610")
        + report_row(partnership, "&#160;", row_class="rh", label="Prologis LP | Notes 2029")
        + report_row("dei_TradingSymbol", "PLD/29")
        + report_row(partnership, "&#160;", row_class="rh", label="Prologis LP | Notes 2040")
        + report_row("dei_TradingSymbol", "PLD/40")
        + "</table>"
    )  # fmt: skip
    listed = edgar.parse_cover_page(html)
    assert [(row["trading_symbol"], row["registrant_cik"]) for row in listed] == [
        ("PLD", None),
        ("PLD/29", 1045610),
        ("PLD/40", 1045610),
    ]


def test_cover_page_before_mandatory_tagging_has_one_section_without_exchange() -> None:
    html = "<table>" + report_row("dei_TradingSymbol", "shld") + "</table>"
    assert edgar.parse_cover_page(html) == [
        {
            "section": None,
            "security_title": None,
            "trading_symbol": "SHLD",
            "exchange": None,
            "registrant_cik": None,
        }
    ]
    assert edgar.parse_cover_page("<table>" + report_row("dei_DocumentType", "10-K")) == []


def test_fact_rows_keep_selected_concepts_from_2012_with_their_filing() -> None:
    document = {
        "facts": {
            "us-gaap": {
                "EarningsPerShareDiluted": {
                    "units": {
                        "USD/shares": [
                            {
                                "start": "2016-06-26",
                                "end": "2016-09-24",
                                "val": 1.67,
                                "accn": "0001628280-16-020309",
                                "fy": 2016,
                                "fp": "FY",
                                "form": "10-K",
                                "filed": "2016-10-26",
                                "frame": "CY2016Q3",
                            },
                            {
                                "end": "2010-09-25",
                                "val": 2.16,
                                "accn": "0001193125-10-238044",
                                "filed": "2010-10-27",
                            },
                        ]
                    }
                },
                "AccountsPayableCurrent": {"units": {"USD": [{"end": "2016-09-24", "val": 1}]}},
            },
            "dei": {
                "EntityCommonStockSharesOutstanding": {
                    "units": {
                        "shares": [
                            {
                                "end": "2016-10-14",
                                "val": 5332313000,
                                "accn": "0001628280-16-020309",
                                "filed": "2016-10-26",
                            }
                        ]
                    }
                }
            },
        }
    }
    rows = list(edgar.fact_rows(320193, document))
    assert [(row["concept"], row["value"]) for row in rows] == [
        ("EarningsPerShareDiluted", 1.67),
        ("EntityCommonStockSharesOutstanding", 5332313000.0),
    ]
    assert rows[0]["period_start"] == date(2016, 6, 26)
    assert rows[1]["period_start"] is None
    assert rows[1]["fiscal_year"] is None


def test_fund_tickers_pair_each_class_with_its_fund() -> None:
    content = orjson.dumps(
        {
            "fields": ["cik", "seriesId", "classId", "symbol"],
            "data": [[36405, "S000002277", "C000005944", "VOO"], [2110, "S000009184", "C1", ""]],
        }
    )
    assert edgar.parse_fund_tickers(content) == [
        {"cik": 36405, "series_id": "S000002277", "class_id": "C000005944", "symbol": "VOO"}
    ]
    # The archive's captures can start with a byte order mark.
    assert edgar.parse_fund_tickers(b"\xef\xbb\xbf" + content) == edgar.parse_fund_tickers(content)


def full_index(*lines: str) -> bytes:
    header = (
        "Description:           Master Index of EDGAR Dissemination Feed\n"
        "Last Data Received:    December 10, 2026\n\n\n\n"
        "CIK|Company Name|Form Type|Date Filed|Filename\n" + "-" * 80 + "\n"
    )
    return gzip.compress((header + "\n".join(lines) + "\n").encode("latin-1"))


def test_the_full_index_lists_each_filing_once_for_each_of_its_filers() -> None:
    archive = full_index(
        "320193|Apple Inc.|8-K|2026-11-02|edgar/data/320193/0000320193-26-000020.txt",
        "1000045|NICHOLAS FINANCIAL|10-Q|2021-08-12|edgar/data/1000045/0001564590-21-043733.txt",
        "1047862|CON ED|10-K|2021-02-18|edgar/data/1047862/0001047862-21-000008.txt",
        "23632|CON ED OF NY|10-K|2021-02-18|edgar/data/23632/0001047862-21-000008.txt",
        "1|Caf\u00e9 SA|6-K|2021-02-18|edgar/data/1/0000000001-21-000001.txt",
    )
    index = edgar.parse_full_index(archive)
    assert index.rows() == [
        (320193, "0000320193-26-000020", "8-K", date(2026, 11, 2)),
        (1000045, "0001564590-21-043733", "10-Q", date(2021, 8, 12)),
        (1047862, "0001047862-21-000008", "10-K", date(2021, 2, 18)),
        (23632, "0001047862-21-000008", "10-K", date(2021, 2, 18)),
        (1, "0000000001-21-000001", "6-K", date(2021, 2, 18)),
    ]


def feed_item(accession: str, accepted: str) -> str:
    return (
        "<item><title>Filer</title><edgar:xbrlFiling>"
        "<edgar:formType>8-K</edgar:formType>"
        f"<edgar:accessionNumber>{accession}</edgar:accessionNumber>"
        "<edgar:fileNumber>001-36743</edgar:fileNumber>"
        f"<edgar:acceptanceDatetime>{accepted}</edgar:acceptanceDatetime>"
        "</edgar:xbrlFiling></item>"
    )


def xbrl_feed(*items: str) -> bytes:
    return ("<rss><channel>" + "".join(items) + "</channel></rss>").encode("cp1252")


def test_the_xbrl_feed_states_acceptance_times_in_eastern_time() -> None:
    feed = xbrl_feed(
        feed_item("0000320193-26-000020", "20261102163023"),
        feed_item("0000320193-26-000015", "20260730163005"),
    )
    assert edgar.parse_xbrl_feed(feed).rows() == [
        ("0000320193-26-000020", datetime(2026, 11, 2, 21, 30, 23, tzinfo=UTC)),
        ("0000320193-26-000015", datetime(2026, 7, 30, 20, 30, 5, tzinfo=UTC)),
    ]


def test_an_xbrl_feed_item_without_an_acceptance_time_fails_the_parse() -> None:
    broken = feed_item("0000320193-26-000015", "").replace("<edgar:acceptanceDatetime>", "")
    feed = xbrl_feed(broken, feed_item("0000320193-26-000020", "20261102163023"))
    with pytest.raises(ValueError, match="2 items in the XBRL feed, 1 with both fields"):
        edgar.parse_xbrl_feed(feed)


def index_page(form: str, filed: str, accepted: str, period: str = "", items: str = "") -> str:
    """The header of a filing's index page; `accepted` is in Eastern time, as EDGAR states it."""
    report = (
        '<div class="formGrouping"><div class="infoHead">Period of Report</div>\n'
        f'<div class="info">{period}</div></div>'
        if period
        else ""
    )
    listed = (
        '<div class="formGrouping"><div class="infoHead">Items</div>\n'
        f'<div class="info">{items}</div></div>'
        if items
        else ""
    )
    return f"""
   <div id="formHeader">
      <div id="formName">
         <strong>Form {form}</strong> - Current report
      </div>
   </div>
      <div class="formGrouping">
         <div class="infoHead">Filing Date</div>
         <div class="info">{filed}</div>
         <div class="infoHead">Accepted</div>
         <div class="info">{accepted}</div>
         <div class="infoHead">Documents</div>
         <div class="info">16</div>
      </div>{report}{listed}"""


# The header of AMD's index page for its earnings release of 28 January 2020.
INDEX_PAGE = index_page(
    "8-K",
    "2020-01-28",
    "2020-01-28 16:17:02",
    period="2020-01-28",
    items=(
        "Item 2.02: Results of Operations and Financial Condition<br />"
        "Item 7.01: Regulation FD Disclosure<br />"
        "Item 9.01: Financial Statements and Exhibits<br />"
    ),
)


def test_an_index_page_states_the_header_with_the_acceptance_time_in_eastern_time() -> None:
    assert edgar.filing_header(INDEX_PAGE) == edgar.Header(
        form="8-K",
        filed=date(2020, 1, 28),
        accepted_at=datetime(2020, 1, 28, 21, 17, 2, tzinfo=UTC),
        report_date=date(2020, 1, 28),
        items=("2.02", "7.01", "9.01"),
    )
    summer = index_page("10-Q", "2022-08-24", "2022-08-24 16:21:09")
    assert edgar.filing_header(summer) == edgar.Header(
        form="10-Q",
        filed=date(2022, 8, 24),
        accepted_at=datetime(2022, 8, 24, 20, 21, 9, tzinfo=UTC),
        report_date=None,
        items=(),
    )
    assert edgar.filing_header("<html></html>") == edgar.Header(None, None, None, None, ())


def test_a_listing_gives_the_same_header_as_the_index_page() -> None:
    listed = {
        "form": "8-K",
        "filingDate": "2020-01-28",
        "acceptanceDateTime": "2020-01-28T21:17:02.000Z",
        "reportDate": "2020-01-28",
        "items": "2.02,7.01,9.01",
    }
    fields = [listed[name] for name in edgar.HEADER_COLUMNS]
    assert edgar.Header.of_listing(fields) == edgar.filing_header(INDEX_PAGE)


def test_the_project_uses_its_forms_from_2015_and_depositary_registrations_of_any_date() -> None:
    assert edgar.in_scope("8-K", "2015-01-02")
    assert not edgar.in_scope("8-K", "2014-12-31")
    assert not edgar.in_scope("4", "2026-11-02")
    assert edgar.in_scope("F-6", "1996-05-01")


def submissions(path: Path, main: tuple[dict, ...], page: tuple[dict, ...]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        recent = {"filings": {"recent": columns(*main)}}
        archive.writestr("CIK0000320193.json", orjson.dumps(recent))
        archive.writestr("CIK0000320193-submissions-001.json", orjson.dumps(columns(*page)))
        archive.writestr("CIK0000000001.json", orjson.dumps({"filings": {"recent": {}}}))
    return path


def test_changed_listings_are_those_a_filer_lists_with_another_header(tmp_path: Path) -> None:
    previous = submissions(tmp_path / "a.zip", main=(EARNINGS, ANNUAL), page=(OLD_ANNUAL,))
    early = {**EARNINGS, "acceptanceDateTime": "2026-11-02T16:30:23.000Z"}
    later = {**INSIDER, "accessionNumber": "0000320193-26-000030"}
    # The annual report moves to the older-filings page unchanged, and a new filing comes in.
    current = submissions(tmp_path / "b.zip", main=(later, early), page=(ANNUAL, OLD_ANNUAL))

    changed = list(edgar.changed_listings(previous, current))

    values = [EARNINGS.get(name, "") for name in edgar.HEADER_COLUMNS]
    moved = [early.get(name, "") for name in edgar.HEADER_COLUMNS]
    assert changed == [(320193, EARNINGS["accessionNumber"], tuple(values), tuple(moved))]
    assert list(edgar.changed_listings(previous, previous)) == []
