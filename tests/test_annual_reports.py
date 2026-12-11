from datetime import UTC, datetime

import polars as pl

from disprop.sources import edgar
from disprop.steps.aliases import ALIASES_SCHEMA
from disprop.steps.annual_reports import corpus_reports, document_role, known_names

INDEX = """
<div class="companyInfo">
  <span class="companyName">AMERISOURCEBERGEN CORP (Filer)
 <acronym title="Central Index Key">CIK</acronym>:
 <a href="/cgi-bin/browse-edgar?CIK=0001140859&amp;action=getcompany">0001140859</a></span>
</div>
<table class="tableFile" summary="Document Format Files">
  <tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
  <tr><td>1</td><td>10-K</td>
    <td><a href="/ix?doc=/Archives/x/abc-20210930.htm">abc-20210930.htm</a> <span>iXBRL</span></td>
    <td>10-K</td><td>2467306</td></tr>
  <tr><td>5</td><td>EX-21.1</td><td><a href="/Archives/x/ex21.htm">ex21.htm</a></td>
    <td>EX-21.1</td><td>9230</td></tr>
  <tr><td>&nbsp;</td><td>Complete submission text file</td>
    <td><a href="/Archives/x.txt">0001140859-21-000058.txt</a></td>
    <td>&nbsp;</td><td>8000000</td></tr>
</table>
"""


def test_index_pages_list_documents_and_name_the_filer_as_of_filing() -> None:
    documents = edgar.parse_filing_index(INDEX)

    assert [(d["sequence"], d["document"], d["type"], d["size"]) for d in documents] == [
        (1, "abc-20210930.htm", "10-K", 2467306),
        (5, "ex21.htm", "EX-21.1", 9230),
        (None, "0001140859-21-000058.txt", None, 8000000),
    ]
    assert edgar.parse_filing_filers(INDEX) == [("AMERISOURCEBERGEN CORP", 1140859)]


def test_documents_are_fetched_for_report_text_and_subsidiary_lists() -> None:
    assert document_role("10-K", "10-K", "abc.htm") == "report"
    assert document_role("10-K", "EX-21.1", "ex21.htm") == "subsidiaries"
    assert document_role("10-K", "EX-13", "ex13.htm") == "content"
    assert document_role("10-K", "EX-10.1", "ex10.htm") is None
    assert document_role("20-F", "EX-8.1", "ex81.htm") == "subsidiaries"
    assert document_role("40-F", "EX-1", "aif.htm") == "content"
    assert document_role("40-F", "EX-101.INS", "x.htm") is None
    assert document_role("40-F", "EX-1", "printer.pdf") is None


def test_the_development_corpus_holds_the_sample_firms_annual_reports_of_its_years() -> None:
    def filing(cik: int, accession: str, form: str, year: int) -> dict:
        return {
            "cik": cik,
            "accession": accession,
            "form": form,
            "accepted_at": datetime(year, 3, 1, tzinfo=UTC),
            "report_date": None,
        }

    filings = pl.DataFrame(
        [
            filing(320193, "a", "10-K", 2021),
            filing(320193, "b", "10-K", 2019),
            filing(320193, "c", "8-K", 2021),
            filing(999, "d", "10-K", 2021),
            filing(1046179, "e", "20-F", 2022),
        ]
    )

    assert corpus_reports(filings, "development", None)["accession"].to_list() == ["a", "e"]
    assert corpus_reports(filings, "full", {999})["accession"].to_list() == ["d"]


def test_the_lexicon_holds_names_known_then_and_acronyms_of_firms_listed_then() -> None:
    def utc(year: int) -> datetime:
        return datetime(year, 1, 1, tzinfo=UTC)

    names = (
        pl.DataFrame(
            [
                (1, "Micron Technology Inc", "micron technology", "name", utc(1990), None),
                (1, "Micron Technology Inc", "micron", "short_name", utc(1990), None),
                (2, "Advanced Micro Devices Inc", "amd", "acronym", utc(2015), None),
                (3, "Long Gone Holding Works Corp", "lghw", "acronym", utc(2015), utc(2019)),
                (4, "3M Co", "3", "name", utc(1990), None),
                (4, "Big Ones Two Three Corp", "bott", "acronym", utc(2016), None),
            ],
            schema=["cik", "name", "key", "kind", "valid_from", "valid_to"],
            orient="row",
        )
        .with_columns(pl.col("valid_from").alias("known_at"))
        .cast(pl.Schema(ALIASES_SCHEMA))
    )
    known = known_names(names, utc(2021))
    assert known.full == {"micron technology"}
    # "amd" has fewer than four letters; the firm listed until 2019 is no longer listed then.
    assert known.other == {"micron", "bott"}
