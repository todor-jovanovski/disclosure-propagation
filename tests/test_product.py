"""The product's forecasts: the served history, a trained model, live forecasts and their log."""

import json
import subprocess
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop import preregistration
from disprop.forecast import forecasters, product
from disprop.forecast.forecasters import FEATURES, Trial
from disprop.forecast.forecasts import Run
from disprop.forecast.product import (
    IMPACT_FORECASTS_SCHEMA,
    LIVE_FORECASTS_SCHEMA,
    ProductModel,
    latest_model,
    live_forecasts,
    model_partition,
    resolved_forecasts,
)
from disprop.forecast.prospective import ForecastLog, LogChangedError, commit
from disprop.forecast.tasks import PRIMARY, task_named
from disprop.forecast.walkforward import WALK_FORWARD
from disprop.live.forecasts import with_realized
from disprop.pipeline import Runner
from disprop.preregistration import HoldoutClosedError
from tests.forecast_store import CORPUS, close_at, session_after

TRAINED = date(2021, 9, 1)
DRIFT = task_named("post_reaction-drift_5")
SMALL = Trial(
    model={
        "params": {
            "num_leaves": 5, "min_data_in_leaf": 25, "feature_fraction": 1.0, "learning_rate": 0.05
        },
        "rounds": 60,
    }
)  # fmt: skip


@pytest.fixture(scope="module")
def trained(forecast_runner: Runner) -> Iterator[Runner]:
    """The store with both tags set, a model of two tasks trained in September 2021."""
    small = replace(FEATURES, trials=(SMALL,), libraries=())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(preregistration, "_has_tag", lambda repository, tag: True)
        patch.setitem(forecasters.FORECASTERS, "features", small)
        patch.setattr(product, "FEATURES", small)
        forecast_runner.run("past_outcomes")
        forecast_runner.run(
            "product_models", [model_partition(CORPUS, task, TRAINED) for task in (PRIMARY, DRIFT)]
        )
        yield forecast_runner


def _empty_log() -> pl.DataFrame:
    return pl.DataFrame(schema=LIVE_FORECASTS_SCHEMA)


def _event(runner: Runner, after: date) -> dict:
    """The first release after a day."""
    events = runner.context.tables.read("events").sort("first_accepted_at")
    return events.filter(pl.col("day0") > after, pl.col("filing_lag") == 0).row(0, named=True)


def test_a_trained_model_reads_back_as_it_was(trained: Runner) -> None:
    model = latest_model(trained.context, CORPUS, PRIMARY)
    assert model is not None and model.version == "2021-09-01"
    again = ProductModel.of(pl.DataFrame(model.rows(), schema=product.PRODUCT_MODELS_SCHEMA))
    x = np.random.default_rng(1).normal(size=(5, len(model.names))).astype(np.float32)
    assert np.array_equal(model.boosters.predict(x), again.boosters.predict(x))
    assert set(model.scores) == {0.8, 0.95} and "" in model.scores[0.8]
    assert again.names == model.names


def test_a_release_is_forecast_once_before_its_outcome(trained: Runner) -> None:
    event = _event(trained, TRAINED)
    now = event["first_accepted_at"] + timedelta(minutes=10)
    made = live_forecasts(trained.context, CORPUS, PRIMARY, _empty_log(), now)
    mine = made.filter(event_id=event["event_id"])
    assert mine.height > 0 and mine.get_column("realized").is_null().all()
    assert (made.get_column("known_at") == now).all()
    assert (made.get_column("resolved_at") > now).all()
    for row in mine.iter_rows(named=True):
        assert row["lower_95"] <= row["lower_80"] <= row["upper_80"] <= row["upper_95"]
        assert row["drivers"] and row["model"] == "2021-09-01"
    # What the log holds is not forecast again.
    assert live_forecasts(trained.context, CORPUS, PRIMARY, made, now).is_empty()
    # Once the outcome is known, it is too late.
    late = close_at(event["day0"]) + timedelta(hours=5)
    assert (
        live_forecasts(trained.context, CORPUS, PRIMARY, _empty_log(), late)
        .filter(event_id=event["event_id"])
        .is_empty()
    )


def test_drift_waits_for_the_window_to_close(trained: Runner) -> None:
    event = _event(trained, TRAINED)
    before = close_at(event["window_end"]) - timedelta(hours=1)
    after = close_at(event["window_end"]) + timedelta(hours=5)
    early, due = (
        live_forecasts(trained.context, CORPUS, DRIFT, _empty_log(), moment).filter(
            event_id=event["event_id"]
        )
        for moment in (before, after)
    )
    assert early.is_empty() and due.height > 0
    assert due.item(0, "resolved_at") == close_at(session_after(event["window_end"], 5))


def test_ranges_adapt_to_the_models_own_misses(trained: Runner) -> None:
    event = _event(trained, date(2021, 11, 1))
    now = event["first_accepted_at"] + timedelta(minutes=10)
    plain = live_forecasts(trained.context, CORPUS, PRIMARY, _empty_log(), now)
    groups = ["vix_tercile", "event_class", "size_group", "role"]
    chosen = plain.filter(event_id=event["event_id"]).row(0, named=True)
    # Two hundred earlier forecasts of its Calibration group, each missed by far.
    events = trained.context.tables.read("outcomes").filter(
        pl.col("role") == chosen["role"], pl.col("announcement_car").is_not_null()
    )
    missed = pl.concat([plain.filter(cik=chosen["cik"], role=chosen["role"]).head(1)] * 200)
    keys = events.head(200)
    logged = missed.head(keys.height).with_columns(
        keys.get_column("event_id"),
        keys.get_column("cik"),
        pl.lit(now - timedelta(days=30)).cast(pl.Datetime("us", "UTC")).alias("resolved_at"),
        pl.lit(1e-6).alias("unit"),
        *(pl.lit(chosen[name], missed.schema[name]).alias(name) for name in groups),
    )
    past = resolved_forecasts(
        logged, trained.context.tables.read("outcomes"), PRIMARY, "2021-09-01", now
    )
    assert past.height == logged.height
    adapted = live_forecasts(trained.context, CORPUS, PRIMARY, logged, now)
    keys = {"event_id": chosen["event_id"], "cik": chosen["cik"], "role": chosen["role"]}
    wider = adapted.filter(**keys).row(0, named=True)
    assert wider["upper_80"] - wider["lower_80"] > chosen["upper_80"] - chosen["lower_80"]
    assert wider["expected"] == pytest.approx(chosen["expected"])


def test_the_walk_forward_forecasts_take_the_served_shape(trained: Runner) -> None:
    year = next(period for period in WALK_FORWARD if period.name == "2021")
    partition = Run(CORPUS, PRIMARY, year, forecasters.FORECASTERS["features"]).partition
    for step in ("forecast_tuning", "forecasts", "forecast_attributions", "impact_forecasts"):
        trained.run(step, [partition])
    served = trained.context.tables.read("impact_forecasts", [partition])
    assert served.schema == pl.Schema(IMPACT_FORECASTS_SCHEMA)
    assert served.height == trained.context.tables.read("forecasts", [partition]).height
    first = served.row(0, named=True)
    assert first["known_at"] < first["resolved_at"] and first["realized"] is not None
    assert first["model"] == "walk-forward 2021" and first["drivers"]


def test_live_forecasts_wait_for_the_holdout(
    trained: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        preregistration, "_has_tag", lambda repository, tag: tag == preregistration.TAG
    )
    with pytest.raises(HoldoutClosedError):
        live_forecasts(trained.context, CORPUS, PRIMARY, _empty_log())


def _forecast(day: date, **more: object) -> pl.DataFrame:
    made = datetime(day.year, day.month, day.day, 15, tzinfo=UTC)
    row = {
        **dict.fromkeys(LIVE_FORECASTS_SCHEMA),
        "event_id": "e", "source_cik": 1, "cik": 2, "role": "supplier", "moment": "release",
        "outcome": "transfer", "known_at": made, "session": day,
        "resolved_at": made + timedelta(hours=6), "expected": 0.01, "vix_tercile": 1,
        "drivers": [{"feature": "vix", "group": "regime", "value": 20.0, "median": 0.001,
                     "width": 0.0}],
        "model": "2027-01-01", "unit": 0.02, **more,
    }  # fmt: skip
    return pl.DataFrame([row], schema=LIVE_FORECASTS_SCHEMA)


def test_the_log_is_append_only_and_shows_any_change(tmp_path: Path) -> None:
    log = ForecastLog(tmp_path / "log", tmp_path / "repo" / "hashes.csv")
    first, second = date(2027, 1, 4), date(2027, 1, 5)
    log.append(_forecast(first))
    log.append(_forecast(first, cik=3))
    log.append(_forecast(second))
    assert log.read().equals(
        pl.concat([_forecast(first), _forecast(first, cik=3), _forecast(second)])
    )
    # The day still running stays open.
    assert log.close(second) == [first] and log.close(second) == []
    assert log.close(date(2027, 1, 6)) == [second]
    assert [count for _, count, _ in log.recorded()] == [2, 1] and log.verify() == 3
    with pytest.raises(LogChangedError):
        log.append(_forecast(first, cik=4))
    file = tmp_path / "log" / "2027-01-04.jsonl"
    row = json.loads(file.read_text().splitlines()[0])
    lines = file.read_text().replace('"expected": 0.01', '"expected": 0.02')
    assert row["expected"] == 0.01
    file.write_text(lines)
    with pytest.raises(LogChangedError, match="2027-01-04"):
        log.verify()


def test_the_hashes_are_committed_alone(tmp_path: Path) -> None:
    def git(*args: str) -> str:
        return subprocess.run(
            ["git", "-C", str(tmp_path), *args], check=True, capture_output=True, text=True
        ).stdout

    git("init", "-q")
    for name, value in (
        ("user.name", "t"), ("user.email", "t@t"), ("commit.gpgsign", "false"),
        ("core.hooksPath", "/dev/null"),
    ):  # fmt: skip
        git("config", name, value)
    (tmp_path / "staged.txt").write_text("someone's work")
    git("add", "staged.txt")
    log = ForecastLog(tmp_path / "log", tmp_path / "forecast-log" / "hashes.csv")
    log.append(_forecast(date(2027, 1, 4)))
    days = log.close(date(2027, 1, 5))
    commit(tmp_path, log.hashes, days)
    assert git("show", "--name-only", "--format=%s", "HEAD").split("\n")[:3] == [
        "Prospective forecast log: 2027-01-04",
        "",
        "forecast-log/hashes.csv",
    ]
    assert "staged.txt" in git("status", "--porcelain")


def test_outcomes_join_the_served_log_and_never_the_file() -> None:
    logged = _forecast(date(2027, 1, 4))
    outcomes = pl.DataFrame(
        {
            "event_id": ["e"], "cik": [2], "role": ["supplier"], "announcement_car": [0.03],
            "drift_5": [None], "drift_20": [None],
        },
        schema_overrides={"drift_5": pl.Float64, "drift_20": pl.Float64},
    )  # fmt: skip
    found = with_realized(logged, outcomes)
    assert found.item(0, "realized") == 0.03 and logged.item(0, "realized") is None
