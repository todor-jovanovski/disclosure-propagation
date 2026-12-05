import zipfile
from datetime import UTC, date, datetime
from pathlib import Path

import orjson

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
