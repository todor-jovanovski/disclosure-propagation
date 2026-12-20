import re
import zipfile
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import orjson
import polars as pl
import pytest

from disprop.config import Settings
from disprop.http import HttpClient, HttpError
from disprop.pipeline import Context, Registry, RunFailedError, Runner, today
from disprop.raw import RawStore
from disprop.steps import sec
from disprop.tables import Tables
from tests.test_edgar import (
    ANNUAL,
    EARNINGS,
    INDEX_PAGE,
    INSIDER,
    columns,
    feed_item,
    full_index,
    index_page,
    xbrl_feed,
)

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
    steps = [sec.SEC_XBRL_FEED, sec.SEC_SUBMISSIONS, sec.SEC_FULL_INDEX, sec.FILINGS]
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


def test_filings_the_full_index_lists_but_the_file_drops_are_reported(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    archive = tmp_path / "submissions.zip"
    apple = {"name": "Apple Inc.", "filings": {"recent": columns(ANNUAL), "files": []}}
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr("CIK0000320193.json", orjson.dumps(apple))
    # Filed after the snapshot's day, the second filing is too new to be in the file.
    newer = {**EARNINGS, "accessionNumber": "0000320193-26-000031", "filingDate": "2026-12-05"}
    context = context_with_snapshot(tmp_path, archive, disseminated=(EARNINGS, ANNUAL, newer))

    runner_for(context).run("filings")

    assert context.tables.read("filings").get_column("accession").to_list() == [
        ANNUAL["accessionNumber"]
    ]
    assert (
        "1 filings in EDGAR's full index are not in SEC's submissions file, such as "
        "0000320193-26-000020"
    ) in caplog.text


def test_filings_wait_for_a_full_index_as_new_as_the_submissions_file(tmp_path: Path) -> None:
    archive = tmp_path / "submissions.zip"
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(
            "CIK0000320193.json", orjson.dumps({"filings": {"recent": columns(EARNINGS)}})
        )
    context = context_with_snapshot(tmp_path, archive)
    keep_snapshot(context, archive, "2026-12-12")

    with pytest.raises(RunFailedError, match="full index of 2026-12-05 is older than"):
        runner_for(context).run("filings")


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
    feed = sec._xbrl_feed(context, "2020-03-03")
    assert feed.get_column("month").to_list() == sec.feed_months(date(2020, 2, 1))
    assert len(requested) == 63

    requested.clear()
    assert sec._xbrl_feed(context, "2020-03-03").equals(feed)
    assert requested == ["2020-03"]

    # Only the current month may be missing, and only in its first week.
    for day in ("2020-03-15", "2020-04-03"):
        with pytest.raises(HttpError, match="returned 403"):
            sec._xbrl_feed(context, day)


EARNINGS_ACCEPTED = datetime(2026, 11, 2, 21, 30, 23, tzinfo=UTC)
# Eastern time given as UTC, as SEC's file of 11 December 2026 gave some filers' times.
EARLY = {**EARNINGS, "acceptanceDateTime": "2026-11-02T16:30:23.000Z"}
# Apple's index page of its earnings release, which states the acceptance time in Eastern time.
EARNINGS_PAGE = index_page("8-K", "2026-11-02", "2026-11-02 16:30:23", items="Item 2.02: Results")


def test_acceptance_times_must_equal_the_xbrl_feeds_to_the_second() -> None:
    listings = pl.DataFrame(
        {
            "cik": [APPLE],
            "accession": [EARNINGS["accessionNumber"]],
            "accepted_at": [EARNINGS_ACCEPTED],
        }
    )
    feed = listings.drop("cik")
    assert sec.feed_suspects(listings, feed) == []
    later = feed.with_columns(accepted_at=EARNINGS_ACCEPTED + timedelta(seconds=1))
    assert sec.feed_suspects(listings, later) == [
        sec.Suspect(
            APPLE, EARNINGS["accessionNumber"], {"accepted_at": EARNINGS_ACCEPTED}, "the XBRL feed"
        )
    ]


def apple_archive(path: Path, *filings: dict) -> Path:
    with zipfile.ZipFile(path, "w") as bundle:
        bundle.writestr(
            "CIK0000320193.json", orjson.dumps({"filings": {"recent": columns(*filings)}})
        )
    return path


def downloading_context(
    tmp_path: Path, archive: Path, feed: bytes, requested: list[str] | None = None
) -> Context:
    """A store with today's XBRL feed, and SEC serving `archive` and the earnings release's page."""
    content = archive.read_bytes()

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if requested is not None:
            requested.append(path.rsplit("/", 1)[1])
        if path.endswith("submissions.zip"):
            return httpx.Response(200, content=content)
        if path.endswith(f"{EARNINGS['accessionNumber']}-index.htm"):
            return httpx.Response(200, content=EARNINGS_PAGE.encode())
        return httpx.Response(404)

    context = serving(tmp_path, handler)
    stored = context.raw.put_bytes(
        source="sec", key="monthly/xbrlrss-2026-11.xml", url="u", content=feed
    )
    snapshot = today(context)[0]
    month = {"snapshot": date.fromisoformat(snapshot), "month": "2026-11", "sha256": stored.sha256}
    feed_partition = pl.DataFrame(
        [{**month, "size": stored.size, "fetched_at": stored.fetched_at}],
        schema=sec.XBRL_FEED_SCHEMA,
    )
    context.tables.write("sec_xbrl_feed", snapshot, feed_partition, fingerprint="test")
    return context


def keep_snapshot(context: Context, archive: Path, snapshot: str = "2026-12-05") -> None:
    """Record `archive` as the submissions snapshot kept on an earlier day."""
    stored = context.raw.put_bytes(
        source="sec", key="bulkdata/submissions.zip", url="u", content=archive.read_bytes()
    )
    row = {"snapshot": date.fromisoformat(snapshot), "sha256": stored.sha256}
    kept = pl.DataFrame(
        [{**row, "size": stored.size, "fetched_at": stored.fetched_at}], schema=sec.SNAPSHOT_SCHEMA
    )
    context.tables.write("sec_submissions", snapshot, kept, fingerprint="test")


EARNINGS_IN_FEED = xbrl_feed(feed_item(EARNINGS["accessionNumber"], "20261102163023"))


def test_a_submissions_file_whose_index_pages_contradict_it_is_not_kept(tmp_path: Path) -> None:
    archive = apple_archive(tmp_path / "submissions.zip", EARLY)
    context = downloading_context(tmp_path, archive, EARNINGS_IN_FEED)

    with pytest.raises(
        RunFailedError,
        match=re.escape(
            "differs from the XBRL feed in 1 filings of 1 filers, and EDGAR's index page of "
            "0000320193-26-000020 states accepted_at 2026-11-02 21:30:23+00:00, not "
            "2026-11-02 16:30:23+00:00"
        ),
    ):
        runner_for(context).run("sec_submissions")

    assert context.tables.partitions("sec_submissions") == []
    # Neither the raw store nor its staging area keeps the refused file.
    assert context.raw.latest("sec", "bulkdata/submissions.zip") is None
    assert not any(context.raw.staging_path("").iterdir())


def test_an_index_page_that_agrees_with_the_file_overrules_the_feed(tmp_path: Path) -> None:
    archive = apple_archive(tmp_path / "submissions.zip", EARNINGS)
    feed = xbrl_feed(feed_item(EARNINGS["accessionNumber"], "20261102113023"))
    context = downloading_context(tmp_path, archive, feed)

    report = runner_for(context).run("sec_submissions")

    assert context.tables.partitions("sec_submissions") == report.computed
    stored = context.raw.latest("sec", "bulkdata/submissions.zip")
    assert stored is not None
    assert context.raw.read_bytes(stored.sha256) == archive.read_bytes()


@pytest.mark.parametrize(
    ("kept", "new", "outcome"),
    [
        # The new file moves a time the last snapshot had right: refused.
        (EARNINGS, EARLY, "states accepted_at 2026-11-02 21:30:23"),
        # The new file corrects a time the last snapshot had wrong: kept.
        (EARLY, EARNINGS, None),
    ],
)
def test_a_change_since_the_last_snapshot_is_settled_by_the_index_page(
    tmp_path: Path, kept: dict, new: dict, outcome: str | None
) -> None:
    archive = apple_archive(tmp_path / "submissions.zip", new)
    context = downloading_context(tmp_path, archive, xbrl_feed())
    keep_snapshot(context, apple_archive(tmp_path / "kept.zip", kept))
    runner = runner_for(context)

    if outcome is None:
        runner.run("sec_submissions")
        assert len(context.tables.partitions("sec_submissions")) == 2
        return
    refusal = rf"differs from the snapshot of 2026-12-05.*{outcome}"
    with pytest.raises(RunFailedError, match=refusal):
        runner.run("sec_submissions")
    assert context.tables.partitions("sec_submissions") == ["2026-12-05"]


def test_a_kept_index_page_confirms_while_only_the_current_page_refuses(tmp_path: Path) -> None:
    requested: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested.append(request.url.path.rsplit("/", 1)[1])
        return httpx.Response(200, content=EARNINGS_PAGE.encode())

    context = serving(tmp_path, handler)
    accession = EARNINGS["accessionNumber"]
    # A copy kept before SEC corrected the filing's acceptance time.
    stale = index_page("8-K", "2026-11-02", "2026-11-02 11:30:23")
    key = f"{accession}/{accession}-index.htm"
    context.raw.put_bytes(source="sec", key=key, url="u", content=stale.encode())
    right = sec.Suspect(APPLE, accession, {"accepted_at": EARNINGS_ACCEPTED}, "the XBRL feed")
    early = EARNINGS_ACCEPTED - timedelta(hours=5)
    wrong = sec.Suspect(APPLE, accession, {"accepted_at": early}, "the XBRL feed")

    assert sec.first_contradiction(context, [right]) is None
    assert requested == [f"{accession}-index.htm"]
    # The current page is now the kept copy, which confirms without a request.
    assert sec.first_contradiction(context, [right]) is None
    assert len(requested) == 1
    assert sec.first_contradiction(context, [wrong]) == (wrong, "accepted_at", EARNINGS_ACCEPTED)
    assert len(requested) == 2


def test_changes_to_filings_the_project_does_not_use_are_not_checked(tmp_path: Path) -> None:
    insider_early = {**INSIDER, "acceptanceDateTime": "2026-11-02T16:30:23.000Z"}
    archive = apple_archive(tmp_path / "submissions.zip", EARNINGS, insider_early)
    requested: list[str] = []
    context = downloading_context(tmp_path, archive, EARNINGS_IN_FEED, requested)
    keep_snapshot(context, apple_archive(tmp_path / "kept.zip", EARNINGS, INSIDER))

    runner_for(context).run("sec_submissions")

    assert requested == ["submissions.zip"]


def test_a_submissions_file_is_checked_against_the_same_days_xbrl_feed(tmp_path: Path) -> None:
    content = apple_archive(tmp_path / "submissions.zip", EARNINGS).read_bytes()
    context = serving(tmp_path, lambda _: httpx.Response(200, content=content))

    with pytest.raises(RunFailedError, match=r"no XBRL feed of .* run sec_xbrl_feed first"):
        runner_for(context).run("sec_submissions")


def test_cover_pages_still_rendering_are_deferred_and_absent_ones_recorded(tmp_path: Path) -> None:
    from disprop.steps.sec import fetch_cover_page

    requests: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request.url.path)
        return httpx.Response(404 if "/1/" in request.url.path else 502)

    context = serving(tmp_path, handler)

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
