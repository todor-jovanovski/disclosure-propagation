from datetime import UTC, date, datetime, time

import polars as pl
import pytest

from disprop.api.urgency import baseline_urgency, hours_to_session, link_weight

NO_SHARE = {
    "revenue_share": None,
    "supplier_dependency": "mentioned",
    "customer_dependency": "mentioned",
    "prominence": "listed",
}


def _at(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), UTC)


def _sessions(*days: date) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "session": list(days),
            "open_at": [_at(day, 14, 30) for day in days],
            "close_at": [_at(day, 21) for day in days],
        }
    )


def test_a_stronger_dependency_weighs_more_up_to_1() -> None:
    assert link_weight("customer", NO_SHARE | {"revenue_share": 0.59}) > link_weight(
        "customer", NO_SHARE
    )
    assert link_weight("customer", NO_SHARE | {"revenue_share": 0.9}) == 1
    assert link_weight("supplier", NO_SHARE | {"customer_dependency": "sole_source"}) > (
        link_weight("supplier", NO_SHARE | {"customer_dependency": "one_of_several"})
    )
    assert link_weight("competitor", NO_SHARE | {"prominence": "principal"}) > link_weight(
        "competitor", NO_SHARE
    )


def test_the_wait_for_the_market_runs_to_the_next_open() -> None:
    friday, monday = date(2022, 7, 29), date(2022, 8, 1)
    sessions = _sessions(friday, monday)

    assert hours_to_session(sessions, _at(friday, 15)) == 0
    assert hours_to_session(sessions, _at(friday, 12)) == 2.5
    # A release after Friday's close waits for Monday's open.
    assert hours_to_session(sessions, _at(friday, 21, 30)) == 65
    assert hours_to_session(sessions, _at(monday, 22)) is None


def test_urgency_halves_for_every_12_hours_until_the_market_opens() -> None:
    assert baseline_urgency(0.6, 0).value == 0.6
    assert baseline_urgency(0.6, 12).value == pytest.approx(0.3)
    assert baseline_urgency(0.6, 36).value == pytest.approx(0.075)
    no_session = baseline_urgency(0.6, None)
    assert (no_session.value, no_session.exposure) == (0, 0.6)
