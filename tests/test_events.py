from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.pipeline import Context
from disprop.raw import RawStore
from disprop.steps.disclosures import DISCLOSURES_SCHEMA
from disprop.steps.events import (
    corpus_event_disclosures,
    event_disclosures,
    find_event_filings,
    merge_events,
)
from disprop.steps.sec import FILINGS_SCHEMA
from disprop.tables import Tables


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
    cik: int = 1,
) -> dict:
    return {
        "cik": cik,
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
    # Results with Regulation FD material, released the day before filing.
    filing("released-with-fd", ["2.02", "7.01", "9.01"], utc(25, 15), date(2026, 11, 24)),
    # Results filed with an agreement signed on the 23rd, which the cover dates the 8-K by.
    filing("with-agreement", ["1.01", "2.02", "9.01"], utc(25, 15), date(2026, 11, 23)),
    filing("not-an-event", ["7.01", "9.01"], utc(25, 15)),
    filing("amendment", ["2.02"], utc(25, 15), form="8-K/A"),
]


def events() -> dict[str, dict]:
    filings = pl.DataFrame(FILINGS, schema=FILINGS_SCHEMA)
    found = find_event_filings(filings, november_2026_sessions())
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


def test_an_earnings_8ks_cover_date_counts_only_without_items_of_other_dates() -> None:
    assert timing("released-with-fd") == (date(2026, 11, 24), date(2026, 11, 25), "event_date", 1)
    assert timing("with-agreement") == (date(2026, 11, 25), date(2026, 11, 25), "acceptance", 0)
    assert events()["with-agreement"]["event_date"] == date(2026, 11, 25)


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


SCREENS_SCHEMA = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "stated_date": pl.Date(),
}
CLASSES_SCHEMA = {"accession": pl.String(), "is_event": pl.Boolean()}


def screens(*rows: tuple[str, datetime, date | None], form: str = "6-K", cik: int = 2):
    return pl.DataFrame(
        [
            {"cik": cik, "accession": a, "form": form, "accepted_at": t, "stated_date": d}
            for a, t, d in rows
        ],
        schema=SCREENS_SCHEMA,
    )


def classes(**decisions: bool) -> pl.DataFrame:
    return pl.DataFrame(
        {"accession": list(decisions), "is_event": list(decisions.values())},
        schema=CLASSES_SCHEMA,
    )


def event_filings(*rows: dict) -> pl.DataFrame:
    return find_event_filings(
        pl.DataFrame(list(rows), schema=FILINGS_SCHEMA), november_2026_sessions()
    )


def test_6ks_are_timed_from_their_dateline_as_8ks_from_their_event_date() -> None:
    found = event_disclosures(
        event_filings(),
        screens(
            # Released at home and filed before the US open on the same day.
            ("same-day", utc(24, 11), date(2026, 11, 24)),
            # Released at home on the 24th and filed the next morning.
            ("filed-next-day", utc(25, 11), date(2026, 11, 24)),
            # No dateline: filed after the close, so the next session reacts.
            ("no-dateline", utc(24, 22), None),
            # Dated by an Asian calendar day that has not yet begun in New York.
            ("dated-ahead", utc(24, 23, 30), date(2026, 11, 25)),
            ("not-a-release", utc(24, 11), None),
        ),
        classes(
            **{
                "same-day": True,
                "filed-next-day": True,
                "no-dateline": True,
                "dated-ahead": True,
                "not-a-release": False,
            }
        ),
        november_2026_sessions(),
    )
    timings = {
        row["accession"]: (row["day0"], row["window_end"], row["day0_basis"], row["filing_lag"])
        for row in found.iter_rows(named=True)
    }
    nov = lambda day: date(2026, 11, day)  # noqa: E731
    assert timings == {
        "same-day": (nov(24), nov(24), "acceptance", 0),
        "filed-next-day": (nov(24), nov(25), "event_date", 1),
        "no-dateline": (nov(25), nov(25), "acceptance", 0),
        "dated-ahead": (nov(25), nov(25), "acceptance", 0),
    }
    assert set(found.get_column("event_class")) == {"earnings"}


def test_earnings_8ks_are_timed_from_the_release_date_their_text_states() -> None:
    filings = event_filings(
        # The cover dates it by an agreement of the 23rd; the release came out on the 24th.
        filing("with-agreement", ["1.01", "2.02", "9.01"], utc(25, 15), date(2026, 11, 23)),
        # The cover gives the 23rd, but Item 2.02 says the release came out on filing.
        filing("cover-early", ["2.02", "9.01"], utc(25, 15), date(2026, 11, 23)),
        # No release date in the text: SEC's metadata times it.
        filing("unstated", ["2.02", "9.01"], utc(25, 15), date(2026, 11, 24)),
        # A Material Event keeps its cover's Event date whatever its exhibits state.
        filing("restructuring", ["2.05"], utc(25, 15), date(2026, 11, 23)),
    )
    found = event_disclosures(
        filings,
        screens(
            ("with-agreement", utc(25, 15), date(2026, 11, 24)),
            ("cover-early", utc(25, 15), date(2026, 11, 25)),
            ("unstated", utc(25, 15), None),
            ("restructuring", utc(25, 15), date(2026, 11, 25)),
            form="8-K",
            cik=1,
        ),
        classes(),
        november_2026_sessions(),
    )
    timings = {
        row["accession"]: (row["event_date"], row["day0"], row["day0_basis"], row["filing_lag"])
        for row in found.iter_rows(named=True)
    }
    nov = lambda day: date(2026, 11, day)  # noqa: E731
    assert timings == {
        "with-agreement": (nov(24), nov(24), "event_date", 1),
        "cover-early": (nov(25), nov(25), "acceptance", 0),
        "unstated": (nov(24), nov(24), "event_date", 1),
        "restructuring": (nov(23), nov(23), "event_date", 2),
    }


def test_officer_changes_and_6ks_count_only_when_classified_as_events() -> None:
    filings = event_filings(
        filing("confirmed", ["5.02"], utc(10, 15)),
        filing("director-only", ["5.02"], utc(12, 15)),
        filing("earnings", ["2.02"], utc(17, 15)),
    )
    found = event_disclosures(
        filings,
        screens(("release", utc(18, 11), None)),
        classes(confirmed=True, **{"director-only": False}, release=True),
        november_2026_sessions(),
    )
    assert sorted(found.get_column("accession")) == ["confirmed", "earnings", "release"]
    with pytest.raises(RuntimeError, match="2 disclosures await classification"):
        event_disclosures(
            filings,
            screens(("release", utc(18, 11), None)),
            classes(**{"director-only": False}),
            november_2026_sessions(),
        )


def test_a_sources_overlapping_windows_form_one_event() -> None:
    sessions = november_2026_sessions()
    filings = event_filings(
        # A restatement decided on the 24th and filed on the 27th: its window runs to the 30th.
        filing("restatement", ["4.02"], utc(27, 18, 30), date(2026, 11, 24)),
        # Earnings on the 25th, inside that window.
        filing("earnings", ["2.02", "9.01"], utc(25, 15)),
        # Earlier earnings of the same Source, and another Source on the 25th, stay apart.
        filing("earlier", ["2.02"], utc(3, 15)),
        filing("other-source", ["2.02"], utc(25, 15), cik=3),
    )
    merged = merge_events(
        event_disclosures(filings, screens(), classes(), sessions), sessions
    ).sort("event_id")

    assert merged.get_column("event_id").to_list() == ["earlier", "earnings", "other-source"]
    event = merged.row(1, named=True)
    assert event["event_class"] == "earnings"
    assert event["material_kinds"] == ["non_reliance"]
    assert event["accessions"] == ["earnings", "restatement"]
    assert (event["event_date"], event["day0"], event["window_end"]) == (
        date(2026, 11, 24),
        date(2026, 11, 24),
        date(2026, 11, 30),
    )
    assert event["day0_basis"] == "event_date"
    assert event["first_accepted_at"] == utc(25, 15)
    # The market could react on the 24th, a session before the first filing.
    assert event["filing_lag"] == 1
    alone = merged.row(0, named=True)
    assert (alone["accessions"], alone["filing_lag"]) == (["earlier"], 0)


def test_6ks_filed_before_the_close_join_the_mornings_release() -> None:
    sessions = november_2026_sessions()
    merged = merge_events(
        event_disclosures(
            event_filings(),
            screens(
                ("release", utc(6, 12), date(2026, 11, 6)),
                ("statements", utc(6, 20), date(2026, 11, 6)),
                # Filed after the close: the market can react only on the 9th.
                ("analysis", utc(6, 23), date(2026, 11, 6)),
            ),
            classes(release=True, statements=True, analysis=True),
            sessions,
        ),
        sessions,
    )
    assert merged.select("event_id", "accessions", "day0", "window_end").rows() == [
        ("release", ["release", "statements"], date(2026, 11, 6), date(2026, 11, 6)),
        ("analysis", ["analysis"], date(2026, 11, 9), date(2026, 11, 9)),
    ]


def test_a_joint_filing_is_an_event_only_of_the_filer_the_corpus_counts_it_for(
    tmp_path: Path,
) -> None:
    sessions = november_2026_sessions()
    # A parent (2) and its subsidiary (1) file one restatement 8-K together.
    joint = [filing("joint", ["4.02"], utc(24, 15), date(2026, 11, 24), cik=cik) for cik in (1, 2)]
    tables = Tables(tmp_path / "tables")
    tables.write(
        "event_filings",
        "all",
        find_event_filings(pl.DataFrame(joint, schema=FILINGS_SCHEMA), sessions),
        "x",
    )
    tables.write(
        "disclosures",
        "gold",
        pl.DataFrame(
            [
                {
                    "cik": 2,
                    "accession": "joint",
                    "form": "8-K",
                    "accepted_at": utc(24, 15),
                    "event_class": "material",
                    "needs_classification": False,
                    "items": ["4.02"],
                }
            ],
            schema=DISCLOSURES_SCHEMA,
        ),
        "x",
    )
    tables.write("sessions", "all", sessions, "x")
    context = Context(Settings(data_dir=tmp_path), tables, RawStore(tmp_path / "raw"))

    found = corpus_event_disclosures(context, "gold")

    assert found.select("cik", "accession").rows() == [(2, "joint")]
