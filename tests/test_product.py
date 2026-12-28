"""The product's forecasts: the served history, a trained model, live forecasts and their log."""

import json
import subprocess
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop import preregistration
from disprop.api.settings import ApiSettings
from disprop.forecast import forecasters, product
from disprop.forecast.attributions import FORECAST_ATTRIBUTIONS_SCHEMA
from disprop.forecast.expected import as_happened, expected_releases
from disprop.forecast.forecasters import FEATURES, Trial
from disprop.forecast.forecasts import FORECASTS_SCHEMA, Run
from disprop.forecast.product import (
    IMPACT_FORECASTS_SCHEMA,
    LIVE_FORECASTS_SCHEMA,
    ProductModel,
    latest_model,
    live_forecasts,
    model_partition,
    pre_event_rows,
    resolved_forecasts,
    served,
)
from disprop.forecast.prospective import ForecastLog, LogChangedError, commit
from disprop.forecast.rows import Sample, load_rows
from disprop.forecast.tasks import PRIMARY, task_named
from disprop.forecast.walkforward import WALK_FORWARD
from disprop.live import forecasts as live
from disprop.live.forecasts import LIVE, with_realized
from disprop.pipeline import Runner
from disprop.preregistration import HoldoutClosedError
from disprop.sources.edgar import EASTERN
from disprop.steps.context_feeds import UPCOMING_SCHEMA
from tests.forecast_store import CORPUS, close_at, session_after

TRAINED = date(2021, 9, 1)
DRIFT = task_named("post_reaction-drift_5")
PRE_EVENT = task_named("pre_event-transfer")
SMALL = Trial(
    model={
        "params": {
            "num_leaves": 5, "min_data_in_leaf": 25, "feature_fraction": 1.0, "learning_rate": 0.05
        },
        "rounds": 60,
    }
)  # fmt: skip


@pytest.fixture(scope="module")
def trained(own_forecast_runner: Runner) -> Iterator[Runner]:
    """The store with both tags set, a model of three tasks trained in September 2021."""
    small = replace(FEATURES, trials=(SMALL,), libraries=())
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(preregistration, "_has_tag", lambda repository, tag: True)
        patch.setitem(forecasters.FORECASTERS, "features", small)
        patch.setattr(product, "FEATURES", small)
        own_forecast_runner.run("past_outcomes")
        own_forecast_runner.run(
            "product_models",
            [model_partition(CORPUS, task, TRAINED) for task in (PRIMARY, DRIFT, PRE_EVENT)],
        )
        yield own_forecast_runner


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


def _expected(runner: Runner, event: dict, **more: object) -> datetime:
    """A calendar feed that dates one Event's release to its day; that day's early morning."""
    day = event["first_accepted_at"].astimezone(EASTERN).date()
    row = {
        **dict.fromkeys(UPCOMING_SCHEMA),
        "cik": event["cik"],
        "release_date": day,
        # Without a time of day, it comes when the company's last release did, after the close.
        **more,
    }
    feed = pl.DataFrame([row], schema=UPCOMING_SCHEMA)
    runner.context.tables.write("earnings_dates", "2099-01-01", feed, "test")
    return datetime.combine(day, time(1, 30), EASTERN).astimezone(UTC)


def _release(runner: Runner) -> dict:
    events = runner.context.tables.read("events").sort("first_accepted_at")
    scheduled = runner.context.tables.read("event_content").filter(
        pl.col("release_kind") == "scheduled_release"
    )
    return (
        events.join(scheduled.select("event_id"), on="event_id", how="semi")
        .filter(pl.col("day0") > TRAINED, pl.col("event_class") == "earnings")
        .row(0, named=True)
    )


def test_releases_expected_today_move_the_session_that_can_react_first() -> None:
    days = [date(2027, 1, day) for day in (4, 5, 6, 7)]
    sessions = pl.DataFrame(
        {
            "session": days,
            "close_at": [datetime.combine(day, time(16), EASTERN).astimezone(UTC) for day in days],
        }
    )
    listed = pl.DataFrame(
        [
            (1, days[1], "before_open"),
            (2, days[1], "after_close"),
            (3, days[1], None),
            (4, days[1], None),
            # Tomorrow's, one a company has made already, and one of a firm outside the Universe.
            (5, days[2], "before_open"),
            (6, days[1], "after_close"),
            (7, days[1], "after_close"),
        ],
        schema={"cik": pl.Int64, "release_date": pl.Date, "time_of_day": pl.String},
        orient="row",
    )
    released = pl.DataFrame(
        [
            (3, datetime(2026, 10, 6, 7, 30, tzinfo=EASTERN)),
            (6, datetime(2026, 12, 20, 16, 5, tzinfo=EASTERN)),
        ],
        schema={"cik": pl.Int64, "accepted_at": pl.Datetime("us", "UTC")},
        orient="row",
    )
    companies = pl.Series([1, 2, 3, 4, 5, 6])

    def day0s(now: datetime) -> dict[int, date]:
        found = expected_releases(listed, released, companies, sessions, now)
        return dict(found.select("cik", "day0").iter_rows())

    morning = datetime.combine(days[1], time(1, 30), EASTERN).astimezone(UTC)
    assert day0s(morning) == {1: days[1], 2: days[2], 3: days[1], 4: days[2]}
    # By noon the morning's releases are out or late.
    assert day0s(morning + timedelta(hours=11)) == {2: days[2], 4: days[2]}


def test_an_expected_release_is_forecast_before_it_happens(trained: Runner) -> None:
    event = _release(trained)
    now = _expected(trained, event)
    made = live_forecasts(trained.context, CORPUS, PRE_EVENT, _empty_log(), now)
    assert made.height > 0 and (made.get_column("known_at") == now).all()
    assert made.get_column("event_id").unique().to_list() == [
        f"expected-{event['cik']}-{now.astimezone(EASTERN).date()}"
    ]
    assert made.item(0, "session") == event["day0"]
    # It reads what the evaluated forecast of the Event read.
    live = pre_event_rows(trained.context, CORPUS, PRE_EVENT, now)
    past = load_rows(trained.context, CORPUS, PRE_EVENT, Sample.EVERYTHING)
    assert live is not None and live.names == past.names
    same = past.frame.with_row_index("_row").filter(event_id=event["event_id"])
    firms = live.frame.with_row_index("_live").join(
        same.select("_row", "cik", "role"), on=["cik", "role"]
    )
    assert firms.height == same.height > 0
    age = live.names.index("link_age_days")
    ours, theirs = live.features[firms["_live"]], past.features[firms["_row"]]
    assert np.allclose(ours[:, age], theirs[:, age], atol=1)
    ours[:, age] = theirs[:, age]
    np.testing.assert_allclose(ours, theirs, rtol=1e-5)
    # Once released, it takes the Event's name; until then nothing else is forecast for it.
    events = trained.context.tables.read("events")
    assert as_happened(made, events).get_column("event_id").unique().to_list() == [
        event["event_id"]
    ]
    assert live_forecasts(trained.context, CORPUS, PRE_EVENT, made, now).is_empty()


def test_no_forecast_from_before_a_release_is_made_after_it(trained: Runner) -> None:
    event = _release(trained)
    now = _expected(trained, event)
    after = event["first_accepted_at"] + timedelta(minutes=5)
    assert live_forecasts(trained.context, CORPUS, PRE_EVENT, _empty_log(), after).is_empty()
    # Nor of a release another day, or by a company that has just released its results.
    assert live_forecasts(
        trained.context, CORPUS, PRE_EVENT, _empty_log(), now - timedelta(days=1)
    ).is_empty()
    day = now.astimezone(EASTERN).date()
    _expected(trained, event, release_date=day + timedelta(days=1))
    assert live_forecasts(
        trained.context, CORPUS, PRE_EVENT, _empty_log(), now + timedelta(days=1)
    ).is_empty()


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


def test_a_forecast_from_before_a_release_is_dated_before_it() -> None:
    days = [date(2027, 1, day) for day in (4, 5, 6)]
    sessions = pl.DataFrame(
        {
            "session": days,
            "open_at": [datetime.combine(day, time(9, 30), EASTERN) for day in days],
            "close_at": [datetime.combine(day, time(16), EASTERN) for day in days],
        }
    ).with_columns(
        pl.col("open_at", "close_at").dt.convert_time_zone("UTC").dt.cast_time_unit("us")
    )
    # Two releases that both move Wednesday: on Tuesday after the close, on Wednesday morning.
    accepted = [
        datetime.combine(day, clock, EASTERN).astimezone(UTC)
        for day, clock in ((days[1], time(16, 5)), (days[2], time(7)))
    ]
    events = pl.DataFrame(
        {"event_id": ["late", "early"], "cik": [1, 2], "first_accepted_at": accepted}
    )
    names = [
        name for name in FORECASTS_SCHEMA if name not in ("event_id", "cik", "role", "session")
    ]
    forecasts = pl.DataFrame(
        [
            {**dict.fromkeys(names), "event_id": name, "cik": cik, "role": "source",
             "session": days[2], "resolved": 2, "event_class": "earnings"}
            for name, cik in (("late", 1), ("early", 2))
        ],
        schema=FORECASTS_SCHEMA,
    )  # fmt: skip
    explained = pl.DataFrame(schema=FORECAST_ATTRIBUTIONS_SCHEMA)
    task = task_named("pre_event-source_reaction")
    shaped = served(task, forecasts, explained, events, sessions, "m")
    evening = [datetime.combine(day, time(20), EASTERN).astimezone(UTC) for day in days]
    assert dict(shaped.select("event_id", "known_at").iter_rows()) == {
        "late": evening[0],
        "early": evening[1],
    }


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
    log.close(date(2027, 1, 5))
    commit(tmp_path, log.hashes)
    assert git("show", "--name-only", "--format=%s", "HEAD").split("\n")[:3] == [
        "Prospective forecast log to 2027-01-04",
        "",
        "forecast-log/hashes.csv",
    ]
    assert "staged.txt" in git("status", "--porcelain")

    # With every hash committed, there is nothing to do.
    head = git("rev-parse", "HEAD")
    commit(tmp_path, log.hashes)
    assert git("rev-parse", "HEAD") == head


def test_the_forecast_loop_forecasts_once_and_closes_the_days(
    trained: Runner, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The live corpus is the store's own under another name.
    tables = trained.context.tables
    for dataset in ("events", "event_features", "event_pairs", "pair_features", "past_outcomes",
                    "outcomes", "shock_cards", "disclosures"):  # fmt: skip
        tables.write(dataset, LIVE, tables.read(dataset, [CORPUS]), "test")
    for dataset in ("event_content", "event_tone"):
        for partition in tables.partitions(dataset):
            if partition.startswith(CORPUS):
                name = partition.replace(CORPUS, LIVE, 1)
                tables.write(dataset, name, tables.read(dataset, [partition]), "test")
    event = _event(trained, TRAINED)
    accepted = event["first_accepted_at"]
    clock = [accepted + timedelta(minutes=1)]
    ran, published, committed, rebasing = [], [], [], []

    def typed(runner: Runner, steps: tuple[str, ...]) -> None:
        ran.append(steps)
        # The model takes nine minutes over the disclosures.
        clock[0] += timedelta(minutes=9)

    def commit(_repository: Path, hashes: Path) -> None:
        if rebasing:
            raise subprocess.CalledProcessError(128, "git", stderr="a rebase is in progress")
        committed.append(hashes.exists())

    monkeypatch.setattr(live, "run_stage", typed)
    monkeypatch.setattr(live, "publish", lambda *_: published.append(clock[0]))
    monkeypatch.setattr(live, "commit", commit)
    monkeypatch.setattr(live, "checkout", lambda: tmp_path)
    tables.write("live_filings", "2021-09-01", pl.DataFrame({"n": [1]}), "test")
    settings = ApiSettings(data_dir=trained.context.settings.data_dir)
    loop = live.ForecastLoop(settings, now=lambda: clock[0])
    loop.log = ForecastLog(tmp_path / "log", tmp_path / live.HASHES)

    first = loop.cycle()
    logged = loop.log.read()
    assert first.made == logged.height > 0 and first.published and ran == [live.NIGHTLY_STEPS]
    assert event["event_id"] in logged.get_column("event_id").to_list()
    # Stamped when made, not when the cycle began to read.
    assert (logged.get_column("known_at") == accepted + timedelta(minutes=10)).all()
    # Nothing new: nothing is read, forecast or published again.
    assert loop.cycle().made == 0 and len(ran) == 1 and len(published) == 1
    # A new filing without prices runs the filings' steps alone, and forecasts nothing twice.
    tables.write("live_filings", "2021-09-01", pl.DataFrame({"n": [2]}), "test")
    again = loop.cycle()
    assert again.made == 0 and again.published and ran[1:] == [live.FILING_STEPS]
    # The loop looked once for a hash left uncommitted. The next day closes the one before, and a
    # repository that cannot take the commit holds nothing up: a later cycle commits it.
    assert committed == [False]
    rebasing.append("feature")
    clock[0] = accepted + timedelta(days=1)
    assert loop.cycle().closed == [accepted.date()] and committed == [False]
    rebasing.clear()
    loop.cycle()
    loop.cycle()
    assert committed == [False, True]
    assert loop.log.verify() == logged.height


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
