from datetime import UTC, date, datetime, timedelta

import polars as pl

from disprop.steps.events import find_events
from disprop.steps.sec import FILINGS_SCHEMA


def november_2026_sessions() -> pl.DataFrame:
    """Weekdays of November 2026, closed on the 26th, with an early close at 13:00 on the 27th."""
    days = [date(2026, 11, 2) + timedelta(days=offset) for offset in range(29)]
    sessions = [day for day in days if day.weekday() < 5 and day != date(2026, 11, 26)]
    return pl.DataFrame(
        {
            "session": sessions,
            "open_at": [datetime(d.year, d.month, d.day, 14, 30, tzinfo=UTC) for d in sessions],
            "close_at": [
                datetime(d.year, d.month, d.day, 18 if d == date(2026, 11, 27) else 21, tzinfo=UTC)
                for d in sessions
            ],
        }
    )


def filing(
    accession: str,
    items: list[str],
    accepted: datetime,
    report: date | None = None,
    *,
    form: str = "8-K",
    filed: date | None = None,
) -> dict:
    return {
        "cik": 1,
        "accession": accession,
        "form": form,
        "filed": filed or accepted.date(),
        "accepted_at": accepted,
        "report_date": report,
        "items": items,
        "primary_document": None,
        "primary_doc_description": None,
        "size": 0,
        "is_xbrl": False,
        "is_inline_xbrl": False,
    }


def utc(day: int, hour: int, minute: int = 0) -> datetime:
    return datetime(2026, 11, day, hour, minute, tzinfo=UTC)


FILINGS = [
    # Earnings after the close on the 25th react on the 27th, across the holiday.
    filing("after-close", ["2.02", "9.01"], utc(25, 21, 30)),
    # After the early close on the 27th, the next session is the 30th.
    filing("after-early-close", ["2.02"], utc(27, 18, 30)),
    # Before the open, the same day reacts.
    filing("pre-open", ["2.02"], utc(27, 13)),
    # Exactly at the close counts as after it.
    filing("at-close", ["2.02"], utc(24, 21)),
    # Released on the 24th and filed the next morning: the release day is Day 0.
    filing("released-before-filing", ["2.02"], utc(25, 15), date(2026, 11, 24)),
    # A quarter-end date entered as the report date is beyond the 8-K deadline and ignored.
    filing("period-end-report", ["2.02"], utc(20, 15), date(2026, 11, 2)),
    # Accepted at 17:45 Eastern: EDGAR dates it the next business day, the market does not.
    filing("evening", ["2.02"], utc(25, 22, 45), date(2026, 11, 25), filed=date(2026, 11, 27)),
    # A restatement decided on the 24th and filed after the early close on the 27th.
    filing("restatement", ["4.02"], utc(27, 18, 30), date(2026, 11, 24)),
    # A restructuring reported 14 sessions late.
    filing("late-material", ["2.05"], utc(20, 15), date(2026, 11, 2)),
    filing("officer-only", ["5.02", "9.01"], utc(25, 15)),
    filing("earnings-and-officer", ["2.02", "5.02"], utc(25, 15)),
    # A report date after the filing is a filer error and falls back to the acceptance date.
    filing("future-report", ["2.06"], utc(24, 15), date(2026, 12, 31)),
    filing("not-an-event", ["7.01", "9.01"], utc(25, 15)),
    filing("amendment", ["2.02"], utc(25, 15), form="8-K/A"),
]


def events() -> dict[str, dict]:
    filings = pl.DataFrame(FILINGS, schema=FILINGS_SCHEMA)
    found = find_events(filings, november_2026_sessions())
    return {row["accession"]: row for row in found.iter_rows(named=True)}


def timing(accession: str) -> tuple[date, date, str, int]:
    row = events()[accession]
    return row["day0"], row["window_end"], row["day0_basis"], row["filing_lag"]


def test_only_earnings_and_item_defined_material_8ks_are_events() -> None:
    expected = {row["accession"] for row in FILINGS} - {"not-an-event", "amendment"}
    assert set(events()) == expected


def test_earnings_filed_on_their_event_date_react_in_the_first_session_closing_after() -> None:
    nov = lambda day: date(2026, 11, day)  # noqa: E731
    assert timing("after-close") == (nov(27), nov(27), "acceptance", 0)
    assert timing("after-early-close") == (nov(30), nov(30), "acceptance", 0)
    assert timing("pre-open") == (nov(27), nov(27), "acceptance", 0)
    assert timing("at-close") == (nov(25), nov(25), "acceptance", 0)
    assert timing("evening") == (nov(27), nov(27), "acceptance", 0)


def test_earnings_released_before_filing_start_on_the_release_day() -> None:
    assert timing("released-before-filing") == (
        date(2026, 11, 24),
        date(2026, 11, 25),
        "event_date",
        1,
    )


def test_event_dates_beyond_the_filing_deadline_fall_back_to_acceptance() -> None:
    assert timing("period-end-report") == (date(2026, 11, 20), date(2026, 11, 20), "acceptance", 14)
    assert timing("late-material") == (date(2026, 11, 20), date(2026, 11, 20), "acceptance", 14)


def test_material_events_start_on_the_event_date_and_run_through_the_filing() -> None:
    restatement = events()["restatement"]
    assert restatement["event_class"] == "material"
    assert restatement["material_kinds"] == ["non_reliance"]
    assert timing("restatement") == (date(2026, 11, 24), date(2026, 11, 30), "event_date", 2)


def test_officer_changes_alone_await_classification() -> None:
    found = events()
    assert found["officer-only"]["needs_classification"]
    assert found["officer-only"]["material_kinds"] == ["officer_change"]
    assert found["earnings-and-officer"]["event_class"] == "earnings"
    assert not found["earnings-and-officer"]["needs_classification"]


def test_report_dates_after_the_filing_fall_back_to_the_acceptance_date() -> None:
    future = events()["future-report"]
    assert future["event_date"] == date(2026, 11, 24)
    assert timing("future-report") == (date(2026, 11, 24), date(2026, 11, 24), "event_date", 0)
