import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import orjson
import polars as pl
import pytest

from disprop.config import Settings
from disprop.http import HttpClient, HttpError
from disprop.pipeline import Context, Registry, RunFailedError, Runner
from disprop.raw import RawStore
from disprop.steps import industries, sec
from disprop.tables import Tables
from tests.test_edgar import ANNUAL, EARNINGS, INDEX_PAGE, columns, full_index, xbrl_feed

APPLE = 320193
SNAPSHOT = date(2026, 12, 5)


def index_line(cik: int, filing: dict) -> str:
    accession = filing["accessionNumber"]
    return f"{cik}|Filer|{filing['form']}|{filing['filingDate']}|edgar/data/{cik}/{accession}.txt"


def context_with_snapshot(
    tmp_path: Path, archive: Path, disseminated: tuple[dict, ...] = (EARNINGS, ANNUAL)
) -> Context:
    """A store with one submissions snapshot and a full index listing Apple's `disseminated`."""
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
                "snapshot": SNAPSHOT,
                "sha256": stored.sha256,
                "size": stored.size,
                "fetched_at": stored.fetched_at,
            }
        ],
        schema=sec.SNAPSHOT_SCHEMA,
    )
    context.tables.write("sec_submissions", "2026-12-05", snapshot, fingerprint="test")
    index = context.raw.put_bytes(
        source="sec",
        key="full-index/2026/QTR4/master.gz",
        url="u",
        content=full_index(*(index_line(APPLE, filing) for filing in disseminated)),
    )
    quarter = {"snapshot": SNAPSHOT, "quarter": "2026q4", "sha256": index.sha256}
    full = pl.DataFrame(
        [{**quarter, "size": index.size, "fetched_at": index.fetched_at}],
        schema=sec.FULL_INDEX_SCHEMA,
    )
    context.tables.write("sec_full_index", "2026-12-05", full, fingerprint="test")
    return context


def runner_for(context: Context) -> Runner:
    steps = [industries.FSDS_SUBMISSIONS, sec.SEC_SUBMISSIONS, sec.SEC_FULL_INDEX, sec.FILINGS]
    return Runner(Registry([*steps, sec.COMPANIES]), context)


def test_filings_listed_on_two_pages_appear_once(tmp_path: Path) -> None:
    archive = tmp_path / "submissions.zip"
    main = {"name": "Apple Inc.", "filings": {"recent": columns(EARNINGS, ANNUAL), "files": []}}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps(main))
        bundle.writestr("CIK0000320193-submissions-001.json", orjson.dumps(columns(ANNUAL)))
    context = context_with_snapshot(tmp_path, archive)
    runner = runner_for(context)

    runner.run("filings")
    runner.run("companies")

    filings = context.tables.read("filings")
    assert filings.get_column("accession").to_list() == [
        ANNUAL["accessionNumber"],
        EARNINGS["accessionNumber"],
    ]
    companies = context.tables.read("companies")
    assert companies.get_column("name").to_list() == ["Apple Inc."]
    first = min(
        date.fromisoformat(ANNUAL["filingDate"]), date.fromisoformat(EARNINGS["filingDate"])
    )
    assert companies.get_column("first_filed").to_list() == [first]


def test_a_filer_whose_company_data_lists_no_filings_is_known_from_its_first_filing_here(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "submissions.zip"
    main = {"name": "Company Name", "filings": {"recent": {}, "files": []}}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps(main))
        bundle.writestr("CIK0000320193-submissions-001.json", orjson.dumps(columns(ANNUAL)))
    context = context_with_snapshot(tmp_path, archive)
    runner = runner_for(context)

    runner.run("filings")
    runner.run("companies")

    first_filed = context.tables.read("companies").get_column("first_filed").to_list()
    assert first_filed == [date.fromisoformat(ANNUAL["filingDate"])]


def test_filings_that_edgar_never_disseminated_are_left_out_with_their_filers(
    tmp_path: Path,
) -> None:
    archive = tmp_path / "submissions.zip"
    test_filing = {**EARNINGS, "accessionNumber": "0000350001-17-905113"}
    apple = {"name": "Apple Inc.", "filings": {"recent": columns(EARNINGS, ANNUAL), "files": []}}
    tester = {"name": "Company Name", "filings": {"recent": columns(test_filing), "files": []}}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps(apple))
        bundle.writestr("CIK0000350001.json", orjson.dumps(tester))
    # The full index lists the earnings release, but neither the test filing nor the annual report.
    context = context_with_snapshot(tmp_path, archive, disseminated=(EARNINGS,))
    runner = runner_for(context)

    runner.run("filings")
    runner.run("companies")

    filings = context.tables.read("filings")
    assert filings.select("cik", "accession").rows() == [(APPLE, EARNINGS["accessionNumber"])]
    assert context.tables.read("companies").get_column("cik").to_list() == [APPLE]


def test_the_full_index_is_read_for_every_quarter_since_2015() -> None:
    quarters = sec.index_quarters(date(2026, 12, 12))
    assert quarters[:2] == [(2015, 1), (2015, 2)]
    assert quarters[-1] == (2026, 4)
    assert len(quarters) == 48
    assert sec.index_quarters(date(2015, 3, 31)) == [(2015, 1)]


def test_the_xbrl_feed_is_read_for_every_month_since_2015() -> None:
    months = sec.feed_months(date(2026, 12, 12))
    assert months[:2] == ["2015-01", "2015-02"]
    assert months[-1] == "2026-12"
    assert len(months) == 144


def test_a_month_of_the_xbrl_feed_is_final_once_fetched_after_its_last_build() -> None:
    # SEC built November 2026 for the last time at 03:17 UTC on 1 December.
    assert not sec.is_final("2026-11", datetime(2026, 11, 30, 12, tzinfo=UTC))
    assert not sec.is_final("2026-11", datetime(2026, 12, 1, 2, tzinfo=UTC))
    assert sec.is_final("2026-11", datetime(2026, 12, 2, tzinfo=UTC))
    assert sec.is_final("2026-12", datetime(2027, 1, 2, tzinfo=UTC))


def serving(tmp_path: Path, handler) -> Context:
    """An empty store whose HTTP requests `handler` answers."""
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    context._http = HttpClient(
        user_agent="t", limits={}, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )
    return context


def test_the_xbrl_feed_downloads_each_month_until_final_and_waits_for_the_first_build(
    tmp_path: Path,
) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path.rsplit("xbrlrss-", 1)[1].removesuffix(".xml"))
        unpublished = request.url.path.endswith("2020-03.xml")
        return httpx.Response(403 if unpublished else 200, content=xbrl_feed())

    context = serving(tmp_path, handler)

    # Fetched now, long after they ended, the months through February 2020 are final.
    feed = sec._xbrl_feed(context, "2020-03-15")
    assert feed.get_column("month").to_list() == sec.feed_months(date(2020, 2, 1))
    assert len(requested) == 63

    requested.clear()
    assert sec._xbrl_feed(context, "2020-03-15").equals(feed)
    assert requested == ["2020-03"]

    # Only the current month may be missing.
    with pytest.raises(HttpError, match="returned 403"):
        sec._xbrl_feed(context, "2020-04-15")


EARNINGS_ACCEPTED = datetime(2026, 11, 2, 21, 30, 23, tzinfo=UTC)


def fsds_row(accepted_at: datetime) -> pl.DataFrame:
    """The Financial Statement Data Sets' row of Apple's earnings release."""
    row = {
        "accession": EARNINGS["accessionNumber"],
        "cik": APPLE,
        "form": "8-K",
        "filed": date(2026, 11, 2),
        "accepted_at": accepted_at,
    }
    schema = industries.FSDS_SUBMISSIONS_SCHEMA
    return pl.DataFrame([{name: row.get(name) for name in schema}], schema=schema)


def test_acceptance_times_within_the_data_sets_rounding_agree() -> None:
    filings = pl.DataFrame(
        {
            "cik": [APPLE],
            "accession": [EARNINGS["accessionNumber"]],
            "accepted_at": [EARNINGS_ACCEPTED],
        }
    )
    rounded = EARNINGS_ACCEPTED.replace(second=0)
    assert sec.contradicted_acceptances(filings, fsds_row(rounded)).is_empty()
    # Eastern time given as UTC, as SEC's file of 11 December 2026 gave some filers' times.
    early = EARNINGS_ACCEPTED - timedelta(hours=5)
    contradicted = sec.contradicted_acceptances(
        filings.with_columns(accepted_at=early), fsds_row(rounded)
    )
    assert contradicted.get_column("accession").to_list() == [EARNINGS["accessionNumber"]]


def downloading_context(tmp_path: Path, archive: Path, fsds_accepted_at: datetime) -> Context:
    """A store with the Data Sets' row of Apple's earnings, and SEC serving `archive`."""
    content = archive.read_bytes()
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    context._http = HttpClient(
        user_agent="t",
        limits={},
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=content)),
        sleep=lambda _: None,
    )
    context.tables.write(
        "fsds_submissions", "2026q4", fsds_row(fsds_accepted_at), fingerprint="test"
    )
    return context


def test_a_submissions_file_the_data_sets_contradict_is_not_kept(tmp_path: Path) -> None:
    archive = tmp_path / "submissions.zip"
    wrong = {**EARNINGS, "acceptanceDateTime": "2026-11-02T16:30:23.000Z"}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps({"filings": {"recent": columns(wrong)}}))
    context = downloading_context(tmp_path, archive, EARNINGS_ACCEPTED)

    with pytest.raises(RunFailedError, match="1 acceptance times of 1 filers"):
        runner_for(context).run("sec_submissions")

    assert context.tables.partitions("sec_submissions") == []


def test_a_submissions_file_the_data_sets_confirm_is_kept(tmp_path: Path) -> None:
    archive = tmp_path / "submissions.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "CIK0000320193.json", orjson.dumps({"filings": {"recent": columns(EARNINGS)}})
        )
    context = downloading_context(tmp_path, archive, EARNINGS_ACCEPTED.replace(second=0))

    report = runner_for(context).run("sec_submissions")

    assert context.tables.partitions("sec_submissions") == report.computed


def test_cover_pages_still_rendering_are_deferred_and_absent_ones_recorded(tmp_path: Path) -> None:
    from disprop.http import HttpError
    from disprop.steps.sec import fetch_cover_page

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(404 if "/1/" in request.url.path else 502)

    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    context._http = HttpClient(
        user_agent="t", limits={}, transport=httpx.MockTransport(handler), sleep=lambda _: None
    )

    # A page EDGAR is still rendering fails after a short retry and is not recorded as missing.
    with pytest.raises(HttpError):
        fetch_cover_page(context, 2, "0000000002-16-000001")
    assert not context.raw.is_missing("sec", "0000000002-16-000001/R1.htm")
    assert len(requests) == 3
    # A page that does not exist is recorded and never requested again.
    assert fetch_cover_page(context, 1, "0000000001-16-000001") is None
    assert fetch_cover_page(context, 1, "0000000001-16-000001") is None
    assert context.raw.is_missing("sec", "0000000001-16-000001/R1.htm")
    assert len(requests) == 4


def test_a_filing_whose_index_page_states_another_acceptance_time_stops(tmp_path: Path) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    accession = "0000002488-20-000006"
    key = f"{accession}/{accession}-index.htm"
    context.raw.put_bytes(source="sec", key=key, url="u", content=INDEX_PAGE.encode())
    accepted = datetime(2020, 1, 28, 21, 17, 2, tzinfo=UTC)

    assert sec.fetch_filing_index(context, 2488, accession, accepted) == INDEX_PAGE.encode()
    # Eastern time given as UTC, as SEC's file of 11 December 2026 gave some filers' times.
    with pytest.raises(RuntimeError, match="states acceptance at 2020-01-28 21:17:02"):
        sec.fetch_filing_index(context, 2488, accession, accepted - timedelta(hours=5))
    missing = "0000002488-20-000007"
    context.raw.record_missing(
        source="sec", key=f"{missing}/{missing}-index.htm", url="u", status=404
    )
    with pytest.raises(RuntimeError, match="has no index page"):
        sec.fetch_filing_index(context, 2488, missing, accepted)
