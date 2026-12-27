"""The rows each forecast task is trained and scored on, from the synthetic store's tables."""

from datetime import date

import numpy as np
import polars as pl
import pytest

from disprop import preregistration
from disprop.forecast.content import content_partition
from disprop.forecast.past_outcomes import PAST_OUTCOMES_SCHEMA
from disprop.forecast.rows import (
    ForecastRows,
    Sample,
    content_moment,
    forecast_rows,
    load_rows,
    sampled_events,
)
from disprop.forecast.tasks import TASKS, task_named
from disprop.forecast.walkforward import (
    EMBARGO_SESSIONS,
    HOLDOUT,
    WALK_FORWARD,
    Period,
    fold_of,
    units_of_return,
    vix_terciles,
)
from disprop.pipeline import Runner
from disprop.preregistration import HoldoutClosedError, NotFrozenError
from tests.forecast_store import CORPUS, SESSIONS, demand


def rows_of(runner: Runner, name: str) -> ForecastRows:
    tables, task = runner.context.tables, task_named(name)
    return forecast_rows(
        task,
        tables.read("outcomes"),
        tables.read("events"),
        tables.read("event_features"),
        tables.read("event_content", [content_partition(CORPUS, content_moment(task.moment))]),
        tables.read("pair_features"),
        pl.DataFrame(schema=PAST_OUTCOMES_SCHEMA),
        tables.read("sessions"),
        tables.read("event_tone", [content_partition(CORPUS, content_moment(task.moment))]),
    )


def column(rows: ForecastRows, name: str) -> np.ndarray:
    return rows.features[:, rows.names.index(name)]


def test_each_moment_knows_more_than_the_one_before(forecast_runner: Runner) -> None:
    before = rows_of(forecast_runner, "pre_event-transfer")
    release = rows_of(forecast_runner, "release-transfer")
    after = rows_of(forecast_runner, "post_reaction-drift_5")

    assert set(before.names) < set(release.names)
    assert set(before.groups) == {"regime", "source", "target", "link"}
    # No attribute of the disclosure is known before it.
    assert not {"filing_lag", "event_earnings", "mentions_at_release", "statements"} & set(
        before.names
    )
    assert set(release.groups) == {*before.groups, "content"}
    assert "prices" not in release.groups and "own_event" not in release.names
    prices = [name for name, group in zip(after.names, after.groups, strict=True)
              if group == "prices"]  # fmt: skip
    assert prices == ["source_reaction", "target_reaction"]
    # A Source's own reaction is forecast without any Target or Link.
    assert set(rows_of(forecast_runner, "release-source_reaction").groups) == {
        "regime", "source", "content",
    }  # fmt: skip


def test_the_sample_is_the_preregistered_one(forecast_runner: Runner) -> None:
    release = rows_of(forecast_runner, "release-transfer").frame
    events = forecast_runner.context.tables.read("events")
    pairs = forecast_runner.context.tables.read("event_pairs")
    late = events.filter(pl.col("filing_lag") > 0).get_column("event_id")
    own = pairs.filter(pl.col("own_event") & (pl.col("role") != "control"))

    assert not release.get_column("event_id").is_in(late.implode()).any()
    assert own.height > 0
    assert release.join(own, on=["event_id", "cik"], how="semi").is_empty()
    # Company 13 never qualifies.
    assert 13 not in release.get_column("cik")
    # Drift keeps the Targets with Events of their own, and the late filings.
    drift = rows_of(forecast_runner, "post_reaction-drift_5").frame
    assert not drift.join(own, on=["event_id", "cik"], how="semi").is_empty()
    assert drift.get_column("event_id").is_in(late.implode()).any()
    # Before the Event, only scheduled releases can be forecast.
    before = rows_of(forecast_runner, "pre_event-source_reaction").frame
    assert set(before.get_column("event_class")) == {"earnings"}


def test_forecasts_are_dated_by_what_they_are_made_for(forecast_runner: Runner) -> None:
    release = rows_of(forecast_runner, "release-transfer").frame
    assert release.get_column("session").equals(release.get_column("day0"), check_names=False)
    assert (release.get_column("resolved") == release.get_column("ordinal")).all()
    drift = rows_of(forecast_runner, "post_reaction-drift_20").frame
    late = drift.filter(pl.col("event_class") == "material").row(0, named=True)
    # Filed two sessions after the fact, so Drift starts after the second one.
    assert SESSIONS.index(late["session"]) == SESSIONS.index(late["day0"]) + 2
    assert late["resolved"] == late["ordinal"] + 20
    assert drift.get_column("ordinal").is_sorted()


def test_features_hold_the_tables_values(forecast_runner: Runner) -> None:
    rows = rows_of(forecast_runner, "release-transfer")
    ids = rows.frame.get_column("event_id").to_list()
    moved = np.array([demand(event_id) for event_id in ids])
    net = sum(
        column(rows, f"net_demand_firm_specific_realized_{size}_novel")
        for size in ("moderate", "major")
    )
    assert np.array_equal(net, moved)
    assert np.array_equal(column(rows, "tone_demand"), moved)
    assert np.array_equal(column(rows, "statements"), np.abs(moved))
    supplier = rows.frame.get_column("role").to_numpy() == "supplier"
    assert np.array_equal(column(rows, "role_supplier"), supplier)
    # Ordered levels as ranks, and a Link without them as missing.
    rank = column(rows, "supplier_dependency")
    competitor = rows.frame.get_column("role").to_numpy() == "competitor"
    assert np.isnan(rank[competitor]).all() and (rank[~competitor] == 2).all()
    assert rows.features.dtype == np.float32
    sectors = [name for name in rows.names if name.startswith("target_sector_")]
    assert (np.sum([column(rows, name) for name in sectors], axis=0) == 1).all()


def test_nothing_is_loaded_before_its_tag(
    forecast_runner: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    context, task = forecast_runner.context, TASKS[0]
    monkeypatch.setattr(preregistration, "_has_tag", lambda repository, tag: False)
    with pytest.raises(NotFrozenError):
        load_rows(context, CORPUS, task, Sample.WALK_FORWARD)
    monkeypatch.setattr(
        preregistration, "_has_tag", lambda repository, tag: tag == preregistration.TAG
    )
    for sample in (Sample.HOLDOUT, Sample.EVERYTHING):
        with pytest.raises(HoldoutClosedError):
            load_rows(context, CORPUS, task, sample)


def test_each_sample_ends_where_it_should() -> None:
    windows = {
        "before": (date(2024, 10, 30), date(2024, 10, 31)),
        "straddling its start": (date(2024, 10, 31), date(2024, 11, 4)),
        "first": (date(2024, 11, 1), date(2024, 11, 1)),
        "last": (date(2026, 10, 30), date(2026, 11, 3)),
        "after": (date(2026, 11, 2), date(2026, 11, 2)),
    }
    events = pl.DataFrame(
        {
            "event_id": list(windows),
            "day0": [day0 for day0, _ in windows.values()],
            "window_end": [end for _, end in windows.values()],
        }
    )

    def held(sample: Sample) -> list[str]:
        return sampled_events(events, sample).get_column("event_id").to_list()

    assert held(Sample.WALK_FORWARD) == ["before", "straddling its start"]
    assert held(Sample.HOLDOUT) == ["before", "first", "last"]
    assert held(Sample.EVERYTHING) == list(windows)


def weekdays(first: date, last: date) -> list[date]:
    days = np.arange(np.datetime64(first), np.datetime64(last))
    return days[np.is_busday(days)].astype(object).tolist()


def test_folds_keep_their_periods_apart_by_the_embargo() -> None:
    sessions = weekdays(date(2017, 1, 2), date(2025, 6, 30))
    ordinal = np.arange(len(sessions))
    for period in (*WALK_FORWARD, HOLDOUT):
        fold = fold_of(period, sessions, ordinal)
        assert fold is not None
        assert sessions[fold.test.start] >= period.start > sessions[fold.test.start - 1]
        for earlier, later in (
            (fold.tune_fit, fold.tune),
            (fold.fit, fold.calibration),
            (fold.tune, fold.calibration),
            (fold.calibration, fold.test),
        ):
            assert later.start - earlier.stop == EMBARGO_SESSIONS
        # The tuning year is the last one fitted, and each period follows the one before it.
        assert fold.tune.stop == fold.fit.stop and fold.tune_fit.start == fold.fit.start == 0
        year = date(period.start.year - 1, period.start.month, 1)
        assert sessions[fold.calibration.start] >= year > sessions[fold.calibration.start - 1]
    assert [period.name for period in WALK_FORWARD] == ["2020", "2021", "2022", "2023", "2024"]


def test_a_period_without_three_years_before_it_has_no_fold() -> None:
    sessions = weekdays(date(2018, 1, 1), date(2021, 6, 30))
    ordinal = np.arange(len(sessions))
    first = Period("2020", date(2020, 1, 1), date(2021, 1, 1))
    assert fold_of(first, sessions, ordinal) is None
    assert fold_of(Period("2021", date(2021, 1, 1), None), sessions, ordinal) is not None
    assert fold_of(Period("2022", date(2022, 1, 1), None), sessions, ordinal) is None


def test_outcomes_are_forecast_in_units_of_the_firms_own_volatility(
    forecast_runner: Runner,
) -> None:
    volatility = np.array([0.01, 0.03, np.nan, 0.02, 0.0, 0.5])
    # Unknown volatility takes the fitted rows' median, which later rows do not move.
    assert units_of_return(volatility, slice(0, 5)).tolist() == [0.01, 0.03, 0.02, 0.02, 0.02, 0.5]
    for name, firm in (("release-transfer", "target"), ("release-source_reaction", "source")):
        rows = rows_of(forecast_runner, name)
        assert rows.volatility == pytest.approx(column(rows, f"{firm}_idiosyncratic_vol_60"))


def test_vix_terciles_come_from_the_fitted_sessions() -> None:
    # Nine calm fitted sessions, one of them with many forecasts, then a turbulent year.
    ordinal = np.array([*range(1, 10), *[9] * 50, 10, 11])
    vix = np.array([*range(11, 20), *[19] * 50, 12, 60], dtype=float)
    terciles = vix_terciles(vix, ordinal, slice(0, 59))
    assert terciles[:9].tolist() == [1, 1, 1, 2, 2, 2, 3, 3, 3]
    assert terciles[-2:].tolist() == [1, 3]
