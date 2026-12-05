import zipfile
from datetime import date
from pathlib import Path

import orjson
import polars as pl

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
