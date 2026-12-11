from datetime import UTC, date, datetime
from pathlib import Path

import polars as pl
import pytest

from disprop import research_model
from disprop.config import Settings
from disprop.novelty import NOVELTY_TASK, Judgment, Judgments, Statement, judged, render
from disprop.pipeline import Context, guarded, selections
from disprop.raw import RawStore
from disprop.steps.events import EVENTS_SCHEMA
from disprop.steps.figures import RELEASE_KINDS_SCHEMA
from disprop.steps.novelty import NOVELTY, _event_reads, _novelty, event_kinds, span
from disprop.steps.statements import SHOCK_STATEMENTS_SCHEMA
from disprop.tables import Tables


def statement(accession: str, number: int, subject: str, stated: str = "") -> Statement:
    return Statement(
        accession=accession,
        number=number,
        accepted=date(2022, 7, 27),
        channel="demand",
        subject=subject,
        quantity_direction="up",
        stated_change=stated,
        quote=f"Demand for {subject} rose.",
    )


EARLIER = [statement("q2", 0, "[Brand 1] demand", "up 20%"), statement("q2", 4, "services demand")]
CURRENT = [statement("q3", 0, "[Brand 1] demand", "up 8%"), statement("q3", 1, "wearables demand")]


def test_the_message_numbers_earlier_statements_oldest_first_and_new_ones_after() -> None:
    message = render("demand", EARLIER, CURRENT)
    assert message.splitlines()[:4] == [
        "Channel: demand",
        "",
        "Earlier statements, oldest first:",
        '[E1] 2022-07-27, subject "[Brand 1] demand"; direction up; stated "up 20%": '
        '"Demand for [Brand 1] demand rose."',
    ]
    assert '[N2] subject "wearables demand"; direction up: "Demand for wearables demand rose."' in (
        message
    )


def test_changed_and_reiterated_count_only_with_a_valid_earlier_statement() -> None:
    results = judged(
        EARLIER,
        CURRENT,
        [
            Judgment(statement=1, earlier=1, novelty="changed"),
            Judgment(statement=2, earlier=7, novelty="reiterated"),
        ],
    )
    assert [(r.novelty, r.model_novelty) for r in results] == [
        ("changed", "changed"),
        ("new", "reiterated"),
    ]
    assert results[0].matched == EARLIER[0]
    unanswered = judged(EARLIER, CURRENT, [Judgment(statement=1, earlier=None, novelty="changed")])
    assert [(r.novelty, r.model_novelty) for r in unanswered] == [
        ("new", "changed"),
        ("new", None),
    ]


def at(month: int, day: int, year: int = 2022) -> datetime:
    return datetime(year, month, day, 12, tzinfo=UTC)


EVENTS = pl.DataFrame(
    {
        "event_id": ["q4-21", "q1", "prelim", "q2", "ceo", "q3"],
        "cik": [1] * 6,
        "first_accepted_at": [at(1, 27), at(4, 28), at(7, 8), at(7, 28), at(8, 15), at(10, 27)],
        "accessions": [["q4-21"], ["q1"], ["prelim"], ["q2", "q2-slides"], ["ceo"], ["q3"]],
    }
)
KINDS = pl.DataFrame(
    {
        "accession": ["q4-21", "q1", "prelim", "q2", "q2-slides", "q3"],
        "release_kind": [
            "scheduled_release",
            "scheduled_release",
            "preliminary_release",
            "update",
            "scheduled_release",
            "scheduled_release",
        ],
        "kind_verified": [True, True, True, True, True, False],
    }
)


def test_an_event_takes_the_strongest_verified_kind_of_its_disclosures() -> None:
    kinds = event_kinds(EVENTS, KINDS)
    assert kinds == {
        "q4-21": "scheduled_release",
        "q1": "scheduled_release",
        "prelim": "preliminary_release",
        "q2": "scheduled_release",
    }


def test_the_span_runs_from_the_previous_scheduled_release() -> None:
    kinds = event_kinds(EVENTS, KINDS)
    q3 = EVENTS.filter(pl.col("event_id") == "q3").row(0, named=True)
    assert span(EVENTS, kinds, q3).get_column("event_id").to_list() == ["q2", "ceo"]
    q2 = EVENTS.filter(pl.col("event_id") == "q2").row(0, named=True)
    assert span(EVENTS, kinds, q2).get_column("event_id").to_list() == ["q1", "prelim"]
    # Without a scheduled release, every earlier Event within the span counts.
    q1 = EVENTS.filter(pl.col("event_id") == "q1").row(0, named=True)
    assert span(EVENTS, {}, q1).get_column("event_id").to_list() == ["q4-21"]
    late = {**q1, "first_accepted_at": at(4, 28, year=2024)}
    assert span(EVENTS, {}, late).is_empty()


def test_the_output_schema_is_strict_and_names_the_match_before_judging() -> None:
    schema = NOVELTY_TASK.output.model_json_schema()
    judgment = schema["$defs"]["Judgment"]
    assert judgment["additionalProperties"] is False
    assert judgment["required"] == ["statement", "earlier", "novelty"]


def test_the_step_judges_each_channel_against_the_span_and_skips_channels_without_history(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # q2late joined q2 but was accepted after q3 began, so q3 is compared with neither its
    # statements nor its Release kind: q2 counts as an update, and the span starts at q1.
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    events = pl.DataFrame(
        [
            {"event_id": "q1", "cik": 1, "first_accepted_at": at(4, 28), "accessions": ["q1"]},
            {
                "event_id": "q2",
                "cik": 1,
                "first_accepted_at": at(7, 28),
                "accessions": ["q2", "q2late"],
            },
            {"event_id": "q3", "cik": 1, "first_accepted_at": at(10, 27), "accessions": ["q3"]},
        ]
    ).with_columns(
        pl.lit("earnings").alias("event_class"),
        pl.lit([], pl.List(pl.String)).alias("material_kinds"),
        pl.lit(date(2022, 1, 1)).alias("event_date"),
        pl.lit(0, pl.Int32).alias("filing_lag"),
        pl.lit(date(2022, 1, 1)).alias("day0"),
        pl.lit("acceptance").alias("day0_basis"),
        pl.lit(date(2022, 1, 1)).alias("window_end"),
    )
    context.tables.write(
        "events",
        "development",
        events.select(EVENTS_SCHEMA.keys()).cast(pl.Schema(EVENTS_SCHEMA)),
        "x",
    )
    disclosures = {
        "q1": (at(4, 28), ["demand"], "scheduled_release"),
        "q2": (at(7, 28), ["demand"], "update"),
        "q3": (at(10, 27), ["demand", "regulation"], "scheduled_release"),
        "q2late": (at(10, 28), ["regulation"], "scheduled_release"),
    }
    for accession, (moment, channels, kind) in disclosures.items():
        rows = [
            {"cik": 1, "accession": accession, "accepted_at": moment, "window": 0, "statement": n,
             "quote": f"{channel} quote", "channel": channel, "subject": f"{channel} subject",
             "quantity_direction": "up", "tone": "positive", "scope": "firm_specific",
             "timing": "realized", "magnitude": "minor", "stated_change": "",
             "control_subtype": "not_applicable", "counterparties": [],
             "quote_verified": True, "counterparties_found": True}
            for n, channel in enumerate(channels)
        ]  # fmt: skip
        context.tables.write(
            "shock_statements", accession, pl.DataFrame(rows, schema=SHOCK_STATEMENTS_SCHEMA), "x"
        )
        row = {
            "cik": 1,
            "accession": accession,
            "accepted_at": moment,
            "release_kind": kind,
            "kind_quote": "q",
            "kind_verified": True,
        }
        context.tables.write(
            "release_kinds", accession, pl.DataFrame([row], schema=RELEASE_KINDS_SCHEMA), "x"
        )

    messages: list[str] = []

    class Model:
        def run(self, task: object, message: str) -> Judgments:
            messages.append(message)
            return Judgments(judgments=[Judgment(statement=1, earlier=2, novelty="changed")])

    monkeypatch.setattr(research_model, "client", lambda _: Model())
    declared = _event_reads(context, "q3")
    with guarded(context, NOVELTY, declared):
        result = _novelty(context, "q3")

    assert len(messages) == 1 and messages[0].startswith("Channel: demand")
    assert result.select(
        "channel", "novelty", "matched_accession", "earlier_statements"
    ).rows() == [
        ("demand", "changed", "q2", 2),
        ("regulation", "new", None, 0),
    ]
    rows = selections(declared["events"])
    assert rows is not None and [selection.where for selection in rows] == [
        (("event_id", ("q3",)),),
        (("cik", (1,)),),
    ]
    assert declared["shock_statements"] == ["q1", "q2", "q2late", "q3"]
