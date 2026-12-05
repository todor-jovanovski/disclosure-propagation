import zipfile
from datetime import date
from pathlib import Path

import orjson
import polars as pl
import pytest

from disprop.config import Settings
from disprop.pipeline import Context, Registry, Runner
from disprop.raw import RawStore
from disprop.steps import sec
from disprop.tables import Tables
from tests.test_edgar import ANNUAL, EARNINGS, columns


def context_with_snapshot(tmp_path: Path, archive: Path) -> Context:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    stored = context.raw.put_bytes(
        source="sec", key="bulkdata/submissions.zip", url="u", content=archive.read_bytes()
    )
    snapshot = pl.DataFrame(
        [
            {
                "snapshot": date(2026, 12, 5),
                "sha256": stored.sha256,
                "size": stored.size,
                "fetched_at": stored.fetched_at,
            }
        ],
        schema=sec.SNAPSHOT_SCHEMA,
    )
    context.tables.write("sec_submissions", "2026-12-05", snapshot, fingerprint="test")
    return context


def test_filings_listed_on_two_pages_appear_once(tmp_path: Path) -> None:
    archive = tmp_path / "submissions.zip"
    main = {"name": "Apple Inc.", "filings": {"recent": columns(EARNINGS, ANNUAL), "files": []}}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps(main))
        bundle.writestr("CIK0000320193-submissions-001.json", orjson.dumps(columns(ANNUAL)))
    context = context_with_snapshot(tmp_path, archive)
    runner = Runner(Registry([sec.SEC_SUBMISSIONS, sec.FILINGS, sec.COMPANIES]), context)

    runner.run("filings")
    runner.run("companies")

    filings = context.tables.read("filings")
    assert filings.get_column("accession").to_list() == [
        ANNUAL["accessionNumber"],
        EARNINGS["accessionNumber"],
    ]
    companies = context.tables.read("companies")
    assert companies.get_column("name").to_list() == ["Apple Inc."]


def test_cover_pages_edgar_never_rendered_are_recorded_missing(tmp_path: Path) -> None:
    import httpx

    from disprop.http import HttpClient, HttpError
    from disprop.steps.sec import fetch_cover_page

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        if request.url.path.endswith("index.json"):
            rendered = "/0000000002" in request.url.path
            names = ["FilingSummary.xml", *(["R1.htm"] if rendered else [])]
            return httpx.Response(
                200, json={"directory": {"item": [{"name": name} for name in names]}}
            )
        return httpx.Response(502)

    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    context._http = HttpClient(
        user_agent="t", limits={}, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )

    assert fetch_cover_page(context, 1, "0000000001-16-000001") is None
    assert fetch_cover_page(context, 1, "0000000001-16-000001") is None
    assert context.raw.is_missing("sec", "0000000001-16-000001/R1.htm")
    # A page the folder lists is a transient failure, retried on the next run.
    with pytest.raises(HttpError):
        fetch_cover_page(context, 2, "0000000002-16-000001")
    assert not context.raw.is_missing("sec", "0000000002-16-000001/R1.htm")
    # Three attempts at the page, one listing, then nothing more for the missing page.
    first_filing = [path for path in requests if "/1/" in path]
    assert len(first_filing) == 4
