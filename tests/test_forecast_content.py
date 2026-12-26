"""An Event's content as features: the components of its Shock card and its surprise measures, from
the disclosures known at each Prediction moment."""

from datetime import UTC, datetime

import polars as pl
import pytest

from disprop.forecast.content import (
    CELLS,
    EVENT_CONTENT_SCHEMA,
    MAGNITUDES,
    NET_COLUMNS,
    STANDINGS,
    event_content,
    known_disclosures,
    statement_features,
)
from disprop.forecast.tasks import Moment
from disprop.steps.figures import RELEASE_KINDS_SCHEMA
from disprop.steps.surprises import GUIDANCE_CHANGES_SCHEMA, SURPRISE_MEASURES_SCHEMA

RELEASED = datetime(2022, 7, 27, 21, 5, tzinfo=UTC)
LATER = datetime(2022, 7, 28, 12, tzinfo=UTC)


def statement(event_id: str, accession: str, **typed: object) -> dict[str, object]:
    return {
        "event_id": event_id,
        "accession": accession,
        "channel": "demand",
        "quantity_direction": "up",
        "tone": "positive",
        "scope": "firm_specific",
        "timing": "realized",
        "magnitude": "minor",
        "novelty": "new",
        "control_subtype": "not_applicable",
        **typed,
    }


EVENTS = pl.DataFrame(
    {
        "event_id": ["a1", "b1", "c1"],
        "first_accepted_at": [RELEASED, RELEASED, RELEASED],
        "accessions": [["a1", "a2"], ["b1"], ["c1"]],
    }
)
DISCLOSURES = pl.DataFrame(
    {
        "accession": ["a1", "a2", "b1", "c1"],
        "accepted_at": [RELEASED, LATER, RELEASED, RELEASED],
    }
)
CARDS = pl.DataFrame(
    [
        statement("a1", "a1", magnitude="major"),
        statement("a1", "a1", magnitude="major", novelty="changed"),
        statement("a1", "a1", magnitude="major", quantity_direction="down", tone="negative"),
        statement("a1", "a1", magnitude="moderate", novelty="reiterated"),
        statement("a1", "a1", channel="pricing", scope="market_wide", timing="forward_looking"),
        # Filed the morning after the release, and so unknown at the Release moment.
        statement("a1", "a2", channel="idiosyncratic", tone="negative",
                  quantity_direction="not_applicable"),
        statement("a1", "a2", channel="corporate_control", control_subtype="acquirer",
                  quantity_direction="not_applicable"),
        statement("a1", "a2", channel="corporate_control", quantity_direction="not_applicable"),
    ]
)  # fmt: skip


def content(moment: Moment, read: tuple[str, ...] = ("a1", "a2", "b1")) -> pl.DataFrame:
    keys = {"cik": 1, "accepted_at": RELEASED}
    kinds = pl.DataFrame(
        [
            {**keys, "accession": "a1", "release_kind": "preliminary_release",
             "kind_verified": True},
            {**keys, "accession": "a2", "release_kind": "scheduled_release",
             "kind_verified": True},
            {**keys, "accession": "b1", "release_kind": "update", "kind_verified": False},
        ],
        schema=RELEASE_KINDS_SCHEMA,
    )  # fmt: skip
    measures = pl.DataFrame(
        [
            {**keys, "accession": "a1", "measure": "sue", "status": "computed", "surprise": 1.5},
            {**keys, "accession": "a1", "measure": "revenue_surprise", "status": "no_figure"},
            {**keys, "accession": "a2", "measure": "sue", "status": "computed", "surprise": -9.0},
            {**keys, "accession": "a2", "measure": "revenue_surprise", "status": "computed",
             "surprise": 0.5},
        ],
        schema=SURPRISE_MEASURES_SCHEMA,
    )  # fmt: skip
    changes = pl.DataFrame(
        [
            {**keys, "accession": "a1", "item": "revenue", "match": "matched", "change": 0.04},
            {**keys, "accession": "a1", "item": "revenue", "match": "matched", "change": 0.02},
            {**keys, "accession": "a1", "item": "gross_margin", "match": "initiated"},
            {**keys, "accession": "a2", "item": "eps_adjusted", "match": "withdrawn"},
        ],
        schema=GUIDANCE_CHANGES_SCHEMA,
    )  # fmt: skip
    known = known_disclosures(EVENTS, DISCLOSURES, moment)
    return event_content(known, read, CARDS, kinds, measures, changes)


def row(moment: Moment, event_id: str) -> dict:
    return content(moment).filter(pl.col("event_id") == event_id).row(0, named=True)


def test_components_net_statements_by_magnitude_and_standing() -> None:
    release = row(Moment.RELEASE, "a1")
    cell = "demand_firm_specific_realized"
    # Two up and one down, all major and none reiterated.
    assert release[f"net_{cell}_major_novel"] == 1
    assert release[f"net_{cell}_moderate_reiterated"] == 1
    assert release[f"net_{cell}_minor_novel"] == 0
    assert release["net_pricing_market_wide_forward_looking_minor_novel"] == 1
    assert release[f"count_{cell}"] == 4 and release["statements"] == 5
    assert release["tone_demand"] == 2 and release["tone_pricing"] == 1


def test_channels_without_a_direction_count_their_statements() -> None:
    after = row(Moment.POST_REACTION, "a1")
    assert after["net_idiosyncratic_minor_novel"] == after["count_idiosyncratic"] == 1
    assert after["net_corporate_control_acquirer_minor_novel"] == 1
    # The change of control without a subtype counts by its Tone and in the total.
    assert after["tone_corporate_control"] == 2 and after["statements"] == 8
    assert sum(after[f"count_{name}"] for name in CELLS) == 7


def test_components_weigh_up_to_the_explanatory_tracks_intensity() -> None:
    weights = {"minor": 1.0, "moderate": 2.0, "major": 3.0}
    standings = {"novel": 1.0, "reiterated": 0.25}
    release = row(Moment.RELEASE, "a1")
    intensity = sum(
        weights[magnitude]
        * standings[standing]
        * release[f"net_demand_firm_specific_realized_{magnitude}_{standing}"]
        for magnitude in MAGNITUDES
        for standing in STANDINGS
    )
    assert intensity == 3.0 + 3.0 - 3.0 + 0.25 * 2.0
    assert len(NET_COLUMNS) == len(CELLS) * len(MAGNITUDES) * len(STANDINGS) == 324


def test_the_release_moment_knows_only_the_first_disclosure() -> None:
    release, after = row(Moment.RELEASE, "a1"), row(Moment.POST_REACTION, "a1")
    assert release["known_at"] == RELEASED and after["known_at"] == LATER
    assert release["net_idiosyncratic_minor_novel"] == 0
    assert (release["release_kind"], after["release_kind"]) == (
        "preliminary_release",
        "scheduled_release",
    )
    # The first disclosure with a measure gives it.
    assert (release["sue"], after["sue"]) == (1.5, 1.5)
    assert (release["revenue_surprise"], after["revenue_surprise"]) == (None, 0.5)
    assert release["guidance_change_revenue"] == pytest.approx(0.03)
    assert (release["guidance_initiated"], release["guidance_withdrawn"]) == (1, 0)
    assert (after["guidance_initiated"], after["guidance_withdrawn"]) == (1, 1)


def test_an_event_without_statements_is_empty_and_one_not_read_is_missing() -> None:
    release = content(Moment.RELEASE)
    assert release.schema == pl.Schema(EVENT_CONTENT_SCHEMA)
    # The Shock statements of c1 were never read.
    assert release.get_column("event_id").to_list() == ["a1", "b1"]
    empty = release.filter(pl.col("event_id") == "b1").row(0, named=True)
    assert empty["statements"] == 0 and empty["sue"] is None
    # An unverified Release kind is unknown.
    assert empty["release_kind"] is None
    # At Post-reaction an Event needs all its disclosures read.
    partly = content(Moment.POST_REACTION, read=("a1", "b1"))
    assert partly.get_column("event_id").to_list() == ["b1"]


def test_statement_features_keep_the_order_asked_for() -> None:
    rows = CARDS.filter(pl.col("accession") == "a1")
    found = statement_features(pl.Series(["zz", "a1"]), rows)
    assert found.get_column("statements").to_list() == [0, 5]
