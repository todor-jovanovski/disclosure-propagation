import re
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import httpx
import orjson
import polars as pl
import pytest

from disprop.config import Settings
from disprop.http import HttpClient
from disprop.pipeline import Context, Registry, Runner
from disprop.raw import RawStore
from disprop.sources import edgar_live
from disprop.steps import live, sec
from disprop.steps.events import known_filings
from disprop.tables import Tables
from tests.test_edgar import index_page

# A Wednesday, and the Friday before it, the date of the latest submissions snapshot.
TODAY = date(2026, 12, 16)
SNAPSHOT = date(2026, 12, 11)
NVIDIA, CONED, CONED_NY, TSMC = 1045810, 1047862, 23632, 1046179
ACCESSION = "0000000002-26-000001"


def entry(form: str, cik: int, accession: str, filed: date, name: str = "C &amp; F") -> str:
    return f"""<entry>
<title>{form} - {name} ({cik:010d}) (Filer)</title>
<link rel="alternate" type="text/html" href="https://www.sec.gov/x/{accession}-index.htm"/>
<summary type="html"> &lt;b&gt;Filed:&lt;/b&gt; {filed.isoformat()} &lt;b&gt;AccNo:&lt;/b&gt;
 {accession} &lt;b&gt;Size:&lt;/b&gt; 1 MB &lt;br&gt;Item 2.02: Results </summary>
<updated>{filed.isoformat()}T16:05:00-05:00</updated>
<category scheme="https://www.sec.gov/" label="form type" term="{form}"/>
<id>urn:tag:sec.gov,2008:accession-number={accession}</id>
</entry>"""


def atom(entries: list[str]) -> str:
    return "<feed><title>Latest Filings - Wed, 16 Dec 2026</title>" + "".join(entries) + "</feed>"


def filing_page(form: str, filed: date, accepted: str, filers: list[int], items: str = "") -> str:
    spans = "".join(
        f'<span class="companyName">FILER {cik} (Filer) <acronym title="Central Index Key">'
        f'CIK</acronym>: <a href="/cgi-bin/browse-edgar?CIK={cik:010d}&amp;action=getcompany">'
        f"{cik:010d}</a></span>"
        for cik in filers
    )
    table = """<table class="tableFile" summary="Document Format Files">
  <tr><th>Seq</th><th>Description</th><th>Document</th><th>Type</th><th>Size</th></tr>
  <tr><td>1</td><td>FORM</td><td><a href="/ix?doc=/x/body.htm">body.htm</a> <span>iXBRL</span>
    </td><td>FORM</td><td>30122</td></tr>
  <tr><td>2</td><td>EX-101.SCH</td><td><a href="/x/s.xsd">s.xsd</a></td><td>EX-101.SCH</td>
    <td>3528</td></tr>
  <tr><td>&nbsp;</td><td>Complete submission text file</td><td><a href="/x.txt">a.txt</a></td>
    <td>&nbsp;</td><td>142003</td></tr>
</table>""".replace("FORM", form)
    return index_page(form, filed.isoformat(), accepted, items=items) + spans + table


def daily_index(*lines: tuple[int, str, str, date]) -> bytes:
    header = (
        "Description:           Daily Index of EDGAR Dissemination Feed by Company Name\r\n"
        "Last Data Received:    December 15, 2026\r\n\r\n"
        "CIK|Company Name|Form Type|Date Filed|File Name\r\n" + "-" * 80 + "\r\n"
    )
    body = "".join(
        f"{cik}|NAME|{form}|{filed:%Y%m%d}|edgar/data/{cik}/{accession}.txt\r\n"
        for cik, form, accession, filed in lines
    )
    return (header + body).encode("latin-1")


class FakeEdgar:
    """EDGAR's feed, index pages, daily indexes and quarter listings, recording each request."""

    def __init__(self) -> None:
        self.feed: dict[str, list[str]] = {"8-K": [], "6-K": []}
        self.pages: dict[str, str] = {}
        self.daily: dict[date, bytes] = {}
        self.requests: list[str] = []
        # 16:00 Eastern on TODAY.
        self.now = datetime(2026, 12, 16, 21, tzinfo=UTC)

    def handler(self, request: httpx.Request) -> httpx.Response:
        url, path = request.url, request.url.path
        if path == "/cgi-bin/browse-edgar":
            self.requests.append(f"feed {url.params['type']} {url.params['start']}")
            start = int(url.params["start"])
            entries = self.feed[url.params["type"]][start : start + edgar_live.FEED_PAGE]
            return httpx.Response(200, text=atom(entries))
        if path.endswith("-index.htm"):
            accession = path.rsplit("/", 1)[1].removesuffix("-index.htm")
            self.requests.append(f"page {accession}")
            page = self.pages.get(accession)
            return httpx.Response(404) if page is None else httpx.Response(200, text=page)
        if path.endswith("index.json"):
            self.requests.append("listing")
            items = [{"name": f"master.{day:%Y%m%d}.idx", "type": "file"} for day in self.daily]
            return httpx.Response(200, content=orjson.dumps({"directory": {"item": items}}))
        match = re.search(r"master\.(\d{8})\.idx$", path)
        if match:
            day = datetime.strptime(match.group(1), "%Y%m%d").date()
            self.requests.append(f"daily {day}")
            content = self.daily.get(day)
            return httpx.Response(403) if content is None else httpx.Response(200, content=content)
        raise AssertionError(f"unexpected request {url}")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeEdgar:
    monkeypatch.setattr(live, "eastern_today", lambda now=None: TODAY)
    made = FakeEdgar()
    monkeypatch.setattr(live, "utc_now", lambda: made.now, raising=False)
    return made


def context(tmp_path: Path, fake: FakeEdgar) -> Context:
    """A fresh context on the same store, as each cycle of the live loop has."""
    made = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    made._http = HttpClient(
        user_agent="t", limits={}, transport=httpx.MockTransport(fake.handler), sleep=lambda _: None
    )
    if not made.tables.partitions("sec_submissions"):
        snapshot = pl.DataFrame(
            [{"snapshot": SNAPSHOT, "sha256": "x", "size": 1, "fetched_at": datetime.now(UTC)}],
            schema=sec.SNAPSHOT_SCHEMA,
        )
        made.tables.write("sec_submissions", SNAPSHOT.isoformat(), snapshot, "test")
    return made


def poll(tmp_path: Path, fake: FakeEdgar, *days: date) -> Context:
    polled = context(tmp_path, fake)
    runner = Runner(Registry([sec.SEC_XBRL_FEED, sec.SEC_SUBMISSIONS, *live.STEPS]), polled)
    for step in live.STEPS:
        runner.run(step.name, [day.isoformat() for day in days], force=True)
    return polled


def rows(polled: Context, day: date) -> list[tuple[int, str, str]]:
    frame = polled.tables.read("live_filings", [day.isoformat()])
    return frame.select("cik", "accession", "via").rows()


def test_the_feed_lists_each_filers_entry_with_its_filing_date_and_form() -> None:
    feed = atom(
        [
            entry("8-K", CONED, "0001047862-26-000040", TODAY),
            entry("6-K", TSMC, "0001046179-26-000077", TODAY + timedelta(days=1)),
        ]
    )
    assert edgar_live.parse_latest_filings(feed) == [
        edgar_live.FeedEntry(CONED, "0001047862-26-000040", "8-K", TODAY, "Filer"),
        edgar_live.FeedEntry(TSMC, "0001046179-26-000077", "6-K", date(2026, 12, 17), "Filer"),
    ]
    # An odd entry is skipped, the daily index lists its filing anyway; a page of them is not.
    odd = entry("8-K", 1, "x", TODAY)
    assert edgar_live.parse_latest_filings(atom([odd, entry("8-K", 2, ACCESSION, TODAY)])) == [
        edgar_live.FeedEntry(2, ACCESSION, "8-K", TODAY, "Filer")
    ]
    with pytest.raises(ValueError, match="no Latest Filings entry"):
        edgar_live.parse_latest_filings(atom([odd]))


def test_the_daily_index_lists_each_filing_once_for_each_filer() -> None:
    content = daily_index(
        (CONED, "8-K", "0001047862-26-000040", TODAY),
        (CONED_NY, "8-K", "0001047862-26-000040", TODAY),
        (4, "4", "0000000004-26-000001", TODAY),
    )
    assert edgar_live.parse_daily_index(content).rows() == [
        (CONED, "0001047862-26-000040", "8-K", TODAY),
        (CONED_NY, "0001047862-26-000040", "8-K", TODAY),
        (4, "0000000004-26-000001", "4", TODAY),
    ]
    assert edgar_live.daily_index_key(TODAY) == "daily-index/2026/QTR4/master.20261216.idx"


def test_an_index_page_gives_the_filings_row() -> None:
    page = edgar_live.read_index_page(
        filing_page("8-K", TODAY, "2026-12-16 16:05:00", [CONED, CONED_NY], "Item 2.02: Results")
    )
    assert page.header.accepted_at == datetime(2026, 12, 16, 21, 5, tzinfo=UTC)
    assert page.header.items == ("2.02",)
    assert page.filers == (CONED, CONED_NY)
    assert (page.primary_document, page.size, page.is_xbrl, page.is_inline_xbrl) == (
        "body.htm",
        142003,
        True,
        True,
    )


def test_while_a_date_is_open_the_feed_says_which_filings_to_read(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    coned, nvidia, tsmc = "0001047862-26-000040", "0001045810-26-000101", "0001046179-26-000077"
    fake.feed["8-K"] = [
        entry("8-K", CONED, coned, TODAY),
        entry("8-K", CONED_NY, coned, TODAY),
        entry("8-K", NVIDIA, nvidia, TODAY),
        # Filed before the snapshot's date: the filings table has it.
        entry("8-K", 7, "0000000007-26-000001", SNAPSHOT - timedelta(days=1)),
    ]
    fake.feed["6-K"] = [entry("6-K", TSMC, tsmc, TODAY)]
    fake.pages[coned] = filing_page("8-K", TODAY, "2026-12-16 16:30:00", [CONED, CONED_NY])
    fake.pages[nvidia] = filing_page(
        "8-K", TODAY, "2026-12-16 16:20:00", [NVIDIA], "Item 2.02: Results"
    )
    fake.pages[tsmc] = filing_page("6-K", TODAY, "2026-12-16 06:00:00", [TSMC])

    polled = poll(tmp_path, fake, TODAY)

    assert sorted(rows(polled, TODAY)) == [
        (CONED_NY, coned, "feed"),
        (NVIDIA, nvidia, "feed"),
        (TSMC, tsmc, "feed"),
        (CONED, coned, "feed"),
    ]
    filings = polled.tables.read("live_filings", [TODAY.isoformat()])
    release = filings.filter(pl.col("cik") == NVIDIA).row(0, named=True)
    assert release["items"] == ["2.02"]
    assert release["accepted_at"] == datetime(2026, 12, 16, 21, 20, tzinfo=UTC)
    assert release["detected_at"] is not None

    # The next poll reads the newest page of each form and only the new filing's index page.
    fake.requests.clear()
    newer = "0001045810-26-000102"
    fake.feed["8-K"].insert(0, entry("8-K", NVIDIA, newer, TODAY))
    fake.pages[newer] = filing_page("8-K", TODAY, "2026-12-16 16:40:00", [NVIDIA])

    polled = poll(tmp_path, fake, TODAY)

    assert fake.requests == ["feed 8-K 0", "feed 6-K 0", f"page {newer}"]
    assert len(rows(polled, TODAY)) == 5


def test_a_filing_accepted_after_the_cutoff_joins_the_next_business_days_date(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    tomorrow = TODAY + timedelta(days=1)
    accession = "0001045810-26-000103"
    fake.feed["8-K"] = [entry("8-K", NVIDIA, accession, tomorrow)]
    fake.pages[accession] = filing_page("8-K", tomorrow, "2026-12-16 17:45:00", [NVIDIA])

    polled = poll(tmp_path, fake, TODAY, tomorrow)

    assert rows(polled, tomorrow) == [(NVIDIA, accession, "feed")]
    assert rows(polled, TODAY) == []


def test_an_index_page_not_posted_yet_is_read_on_the_next_poll(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    accession = "0001045810-26-000101"
    fake.feed["8-K"] = [entry("8-K", NVIDIA, accession, TODAY)]

    assert rows(poll(tmp_path, fake, TODAY), TODAY) == []

    fake.pages[accession] = filing_page("8-K", TODAY, "2026-12-16 16:20:00", [NVIDIA])
    assert rows(poll(tmp_path, fake, TODAY), TODAY) == [(NVIDIA, accession, "feed")]


def test_a_filing_whose_index_page_comes_late_is_read_once_it_does_however_far_down_the_feed(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    late = "0000000009-26-000001"
    fake.feed["8-K"] = [entry("8-K", 9, late, TODAY)]
    assert rows(poll(tmp_path, fake, TODAY), TODAY) == []

    # More than a page of newer filings arrive while its index page is still missing.
    for n in range(150):
        accession = f"0000000010-26-{n:06d}"
        fake.feed["8-K"].insert(0, entry("8-K", 10, accession, TODAY))
        fake.pages[accession] = filing_page("8-K", TODAY, "2026-12-16 15:00:00", [10])
    fake.now += timedelta(hours=1)
    assert len(rows(poll(tmp_path, fake, TODAY), TODAY)) == 150

    fake.pages[late] = filing_page("8-K", TODAY, "2026-12-16 14:00:00", [9])
    fake.now += timedelta(hours=1)
    fake.requests.clear()
    polled = poll(tmp_path, fake, TODAY)

    assert (9, late, "feed") in rows(polled, TODAY)
    # The feed's newest page of each form, and the late page: no deeper reading of the feed.
    assert fake.requests == ["feed 8-K 0", "feed 6-K 0", f"page {late}"]


def test_a_filing_listed_late_below_newer_ones_is_listed_within_the_settling_time(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    for n in range(150):
        accession = f"0000000010-26-{n:06d}"
        fake.feed["8-K"].insert(0, entry("8-K", 10, accession, TODAY))
        fake.pages[accession] = filing_page("8-K", TODAY, "2026-12-16 15:00:00", [10])
    poll(tmp_path, fake, TODAY)

    # EDGAR lists a filing a minute later, but in its place by acceptance, on the second page.
    late = "0000000009-26-000001"
    fake.feed["8-K"].insert(120, entry("8-K", 9, late, TODAY))
    fake.pages[late] = filing_page("8-K", TODAY, "2026-12-16 14:00:00", [9])
    fake.now += timedelta(minutes=1)
    fake.requests.clear()
    polled = poll(tmp_path, fake, TODAY)

    assert (9, late, "feed") in rows(polled, TODAY)
    assert fake.requests == ["feed 8-K 0", "feed 8-K 100", "feed 6-K 0", f"page {late}"]

    # Once the listings have settled, a poll reads the newest page alone.
    fake.now += live.SETTLE
    fake.requests.clear()
    poll(tmp_path, fake, TODAY)
    assert fake.requests == ["feed 8-K 0", "feed 6-K 0"]


def test_a_poll_stops_at_the_filings_of_a_closed_date_though_the_feed_never_listed_them(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    # Started after the daily index closed yesterday, before today's first filing.
    yesterday = TODAY - timedelta(days=1)
    accessions = [f"0000000010-26-{n:06d}" for n in range(150)]
    for accession in accessions:
        fake.pages[accession] = filing_page("8-K", yesterday, "2026-12-15 15:00:00", [10])
    fake.daily[yesterday] = daily_index(*((10, "8-K", a, yesterday) for a in accessions))
    poll(tmp_path, fake, yesterday)
    fake.feed["8-K"] = [entry("8-K", 10, accession, yesterday) for accession in accessions]

    fake.requests.clear()
    poll(tmp_path, fake, TODAY)

    assert fake.requests == ["feed 8-K 0", "feed 6-K 0"]


def test_a_listed_filing_whose_page_came_only_by_the_daily_index_counts_as_found_by_the_feed(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    yesterday = TODAY - timedelta(days=1)
    late, withdrawn = "0000000009-26-000001", "0000000009-26-000002"
    fake.feed["8-K"] = [entry("8-K", 9, late, yesterday), entry("8-K", 9, withdrawn, yesterday)]
    assert rows(poll(tmp_path, fake, yesterday), yesterday) == []

    fake.pages[late] = filing_page("8-K", yesterday, "2026-12-15 08:00:00", [9])
    fake.daily[yesterday] = daily_index((9, "8-K", late, yesterday))
    polled = poll(tmp_path, fake, yesterday)

    assert rows(polled, yesterday) == [(9, late, "feed")]
    assert live.is_closed(polled, yesterday)

    # A closed date's listing whose page never came is not asked for again.
    fake.requests.clear()
    poll(tmp_path, fake, TODAY)
    assert f"page {withdrawn}" not in fake.requests


def test_a_date_closes_with_its_daily_index_which_lists_every_filing(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    yesterday = TODAY - timedelta(days=1)
    found, missed, unlisted = (f"000000000{n}-26-00000{n}" for n in (1, 2, 3))
    fake.feed["8-K"] = [entry("8-K", 1, found, yesterday), entry("8-K", 3, unlisted, yesterday)]
    fake.pages[found] = filing_page("8-K", yesterday, "2026-12-15 08:00:00", [1])
    fake.pages[unlisted] = filing_page("8-K", yesterday, "2026-12-15 09:00:00", [3])
    fake.pages[missed] = filing_page("10-Q", yesterday, "2026-12-15 10:00:00", [2])

    polled = poll(tmp_path, fake, yesterday)
    assert sorted(rows(polled, yesterday)) == [(1, found, "feed"), (3, unlisted, "feed")]
    assert live.open_days(polled) == [day.isoformat() for day in live_range(SNAPSHOT, yesterday)]

    fake.daily[yesterday] = daily_index(
        (1, "8-K", found, yesterday),
        (2, "10-Q", missed, yesterday),
        (4, "4", "0000000004-26-000004", yesterday),
    )
    polled = poll(tmp_path, fake, yesterday)

    # The feed's find keeps when it was found; one the index does not list is not counted.
    assert sorted(rows(polled, yesterday)) == [(1, found, "feed"), (2, missed, "daily_index")]
    assert live.is_closed(polled, yesterday)
    assert yesterday.isoformat() not in live.open_days(polled)


def test_a_date_stays_open_until_its_partition_is_written_from_its_daily_index(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    yesterday = TODAY - timedelta(days=1)
    polled = poll(tmp_path, fake, yesterday)

    # A run stopped after storing the daily index and before writing the partition.
    fake.daily[yesterday] = daily_index()
    url = edgar_live.daily_index_url(yesterday)
    key = edgar_live.daily_index_key(yesterday)
    polled.raw.put_bytes(source="sec", key=key, url=url, content=fake.daily[yesterday])

    assert not live.is_closed(polled, yesterday)
    assert yesterday.isoformat() in live.open_days(polled)
    assert live.is_closed(poll(tmp_path, fake, yesterday), yesterday)


def test_a_date_without_a_daily_index_closes_once_a_later_date_has_one(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    saturday, monday = date(2026, 12, 12), date(2026, 12, 14)
    fake.daily[monday] = daily_index()

    polled = poll(tmp_path, fake, saturday, monday)

    assert rows(polled, saturday) == []
    assert live.is_closed(polled, saturday)
    assert live.open_days(polled) == [
        day.isoformat() for day in live_range(SNAPSHOT, TODAY - timedelta(days=1))
        if day not in (saturday, monday)
    ]  # fmt: skip


def live_range(first: date, last: date) -> Iterator[date]:
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


def test_the_live_dates_run_from_the_snapshot_to_those_a_late_filing_can_carry(
    tmp_path: Path, fake: FakeEdgar
) -> None:
    days = live.live_days(context(tmp_path, fake))
    assert days[0] == SNAPSHOT.isoformat()
    assert days[-1] == (TODAY + timedelta(days=live.DAYS_AHEAD)).isoformat()


def test_event_filings_read_the_live_filings_after_the_snapshot(tmp_path: Path) -> None:
    store = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    base = {
        "form": "8-K", "filed": SNAPSHOT, "accepted_at": datetime(2026, 12, 11, 21, tzinfo=UTC),
        "report_date": SNAPSHOT, "items": ["2.02"], "primary_document": "a.htm",
        "primary_doc_description": "8-K", "size": 1, "is_xbrl": True, "is_inline_xbrl": True,
    }  # fmt: skip
    snapshot = pl.DataFrame([{"cik": 1, "accession": "a", **base}], schema=sec.FILINGS_SCHEMA)
    store.tables.write("filings", "all", snapshot, "test")
    assert known_filings(store).equals(snapshot)

    found = {"detected_at": datetime(2026, 12, 16, tzinfo=UTC), "via": "feed"}
    later = pl.DataFrame(
        [
            {"cik": 1, "accession": "a", **base, **found},
            {"cik": 2, "accession": "b", **base, **found},
        ],
        schema=live.LIVE_FILINGS_SCHEMA,
    )
    store.tables.write("live_filings", TODAY.isoformat(), later, "test")

    assert known_filings(store).select("cik", "accession").rows() == [(1, "a"), (2, "b")]
