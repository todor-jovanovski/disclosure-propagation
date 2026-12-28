"""The comparison of LightGBM with and without an autoencoder, end to end on the synthetic store:
tuning, walk-forward forecasts, scores, tests and the report, each through its pipeline step.

A linear stand-in takes the place of the autoencoder's training, which has tests of its own, so
that the many small fits here need neither PyTorch nor a process each.
"""

import json
from collections.abc import Iterator
from dataclasses import replace

import numpy as np
import polars as pl
import pytest
from typer.testing import CliRunner

from disprop import preregistration
from disprop.forecast import forecasters, representations
from disprop.forecast.autoencoder import Layers, Network
from disprop.forecast.comparison import WALK_FORWARD_SPAN, Span, comparisons
from disprop.forecast.evaluation import pinball_loss
from disprop.forecast.forecasters import (
    ABLATIONS,
    FORECASTERS,
    REPRESENTATIONS,
    SUITES,
    Trial,
    forecasters_of,
)
from disprop.forecast.forecasts import (
    QUANTILE_COLUMNS,
    Run,
    forecast_partitions,
    periods,
    tuning_partitions,
)
from disprop.forecast.models import LEVELS
from disprop.forecast.report import comparison_report
from disprop.forecast.tasks import PRIMARY, task_named
from disprop.forecast.walkforward import HOLDOUT, WALK_FORWARD
from disprop.pipeline import Runner
from tests.forecast_store import CORPUS

# The primary task, and one with overlapping outcomes.
COMPARED = (PRIMARY, task_named("post_reaction-drift_5"))
STEPS = ("forecast_tuning", "forecasts")
SMALL_TREES = {"num_leaves": 5, "min_data_in_leaf": 25, "feature_fraction": 1.0}


def _small_trials(name: str) -> tuple[Trial, ...]:
    """Two quick trials in place of the twelve."""
    compressed = name in ("autoencoder", "pca")
    sizes: tuple[dict[str, object], ...] = ({"size": 8}, {"size": 24}) if compressed else ({}, {})
    return tuple(
        Trial(size, {"params": {**SMALL_TREES, "learning_rate": rate}, "rounds": 60})
        for size, rate in zip(sizes, (0.1, 0.05), strict=True)
    )


# Forecasters whose few trials are quick as they are.
UNTUNED = ("volatility", "industry_transfer", "source_correlation")


def _linear_training(
    rows: np.ndarray, size: int, network: Network, seed: int
) -> tuple[Layers, Layers]:
    """An encoder and its decoder along random directions of the rows' own, drawn by the seed."""
    mixed = np.random.default_rng(seed).normal(size=(2 * size, len(rows))) @ rows
    directions = np.linalg.svd(mixed, full_matrices=False)[2][:size].astype(np.float32)
    nothing = np.zeros(size, np.float32), np.zeros(rows.shape[1], np.float32)
    return [(directions, nothing[0])], [(directions.T, nothing[1])]


@pytest.fixture(scope="module")
def compared(own_forecast_runner: Runner) -> Iterator[Runner]:
    """The store with the Pre-registration frozen, the Final holdout closed, and two tasks
    forecast and compared."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            preregistration, "_has_tag", lambda repository, tag: tag == preregistration.TAG
        )
        patch.setattr(representations, "train_apart", _linear_training)
        for name, forecaster in list(FORECASTERS.items()):
            if name in ("autoencoder_seed_2", "autoencoder_seed_3", "autoencoder_seed_4"):
                # One other seed is enough here.
                patch.delitem(forecasters.FORECASTERS, name)
            elif name == "linear":
                patch.setitem(
                    forecasters.FORECASTERS,
                    name,
                    replace(forecaster, trials=forecaster.trials[6:8]),
                )
            elif name not in UNTUNED:
                trials = _small_trials(name) if forecaster.follows is None else ()
                small = replace(forecaster, trials=trials, libraries=())
                patch.setitem(forecasters.FORECASTERS, name, small)
        own_forecast_runner.run("past_outcomes")
        for step in STEPS:
            own_forecast_runner.run(step, _runs(step))
        for step in ("forecast_scores", "forecast_tests", "coverage_tests"):
            own_forecast_runner.run(step, [*_spans(), *_spans(ABLATIONS)])
        yield own_forecast_runner


def _runs(step: str) -> list[str]:
    return [
        Run(CORPUS, task, period, forecaster).partition
        for task in COMPARED
        for period in WALK_FORWARD
        for forecaster in forecasters_of(task)
        if step == "forecasts" or forecaster.follows is None
    ]


def _spans(suite: str = REPRESENTATIONS) -> list[str]:
    return [Span(CORPUS, task, WALK_FORWARD_SPAN, suite).partition for task in COMPARED]


def _read(runner: Runner, dataset: str, suite: str = REPRESENTATIONS, **keys: str) -> pl.DataFrame:
    tables = runner.context.tables
    partitions = _runs(dataset) if dataset in STEPS else _spans(suite)
    return tables.read(dataset, partitions).filter(**keys)


def test_the_primary_task_is_computed_first_and_the_holdout_is_not_listed(compared: Runner) -> None:
    tuned = [one.name for one in forecasters_of(PRIMARY) if one.follows is None]
    tuning, listed = (
        partitions(compared.context) for partitions in (tuning_partitions, forecast_partitions)
    )
    assert tuned[:4] == ["features", "autoencoder", "pca", "volatility"]
    assert tuning[: len(tuned)] == [f"full-release-transfer-2020-{name}" for name in tuned]
    assert HOLDOUT not in periods()
    # What a task cannot know, it is not forecast from.
    assert not [run for run in tuning if "pre_event" in run and "sentiment" in run]
    assert not [run for run in tuning if "source_reaction" in run and "network" in run]
    assert not [run for run in tuning if "release" in run and "source_correlation" in run]
    # The other seeds forecast the primary task alone, with the settings the first one chose.
    others = [partition for partition in listed if partition not in tuning]
    assert others == [
        f"full-release-transfer-{period.name}-autoencoder_seed_1" for period in WALK_FORWARD
    ]
    assert Run.of(others[0]).tuning == "full-release-transfer-2020-autoencoder"
    assert not any("holdout" in partition for partition in listed)
    run = Run.of("full-post_reaction-drift_20-holdout-pca")
    assert run.period == HOLDOUT and run.task.horizon == 20
    assert run.partition == "full-post_reaction-drift_20-holdout-pca"


def test_every_trial_is_kept_and_the_lowest_loss_chosen(compared: Runner) -> None:
    tuning = _read(compared, "forecast_tuning")
    for _, trials in tuning.group_by("task", "period", "forecaster"):
        chosen = trials.filter("chosen")
        assert chosen.height == 1
        assert chosen.item(0, "loss") == trials.get_column("loss").min()
    boosted = tuning.filter(~pl.col("forecaster").is_in([*UNTUNED, "linear"]))
    rounds = [json.loads(settled)["rounds"] for settled in boosted.get_column("settled")]
    assert all(len(counts) == len(LEVELS) and max(counts) <= 60 for counts in rounds)
    read = dict(tuning.group_by("forecaster").agg(pl.col("columns").unique().sort()).iter_rows())
    assert read["autoencoder"] == read["pca"] == [8, 24] and min(read["features"]) > 400


def test_only_the_compressions_lose_variance(compared: Runner) -> None:
    tuning = _read(compared, "forecast_tuning", task="release-transfer")
    for row in tuning.iter_rows(named=True):
        kept = {entry["group"]: entry["share"] for entry in row["variance_kept"]}
        if row["forecaster"] not in ("autoencoder", "pca"):
            assert kept == {}
            continue
        assert set(kept) == {"all", "regime", "source", "content", "target", "link"}
        assert 0 < kept["all"] < 1


def test_all_forecasters_forecast_the_same_later_rows(compared: Runner) -> None:
    forecasts = _read(compared, "forecasts", task="release-transfer")
    # The store ends in 2021, so the later years' partitions are empty.
    assert set(forecasts.get_column("period")) == {"2020", "2021"}
    years = forecasts.get_column("session").dt.year().cast(pl.String)
    assert years.equals(forecasts.get_column("period"), check_names=False)
    keys = ["event_id", "cik", "role", "outcome"]
    parts = [part.select(keys) for _, part in forecasts.group_by("forecaster")]
    assert len(parts) == len(forecasters_of(PRIMARY))
    assert all(part.equals(parts[0]) for part in parts)
    quantiles = forecasts.select(QUANTILE_COLUMNS).to_numpy()
    assert np.all(np.diff(quantiles, axis=1) >= 0)
    assert np.isfinite(forecasts.select(pl.col("^(lower|upper)_.*$")).to_numpy()).all()
    for percent in (50, 80, 90, 95):
        assert (forecasts[f"lower_{percent}"] <= forecasts[f"upper_{percent}"]).all()


def test_scores_average_within_sessions_and_cover_as_stated(compared: Runner) -> None:
    scores = _read(compared, "forecast_scores", split="all")
    forecasts = _read(compared, "forecasts", task="release-transfer", forecaster="pca")
    losses = pinball_loss(
        forecasts.get_column("outcome").to_numpy(),
        forecasts.select(QUANTILE_COLUMNS).to_numpy(),
        LEVELS,
    )
    by_session = forecasts.with_columns(pl.Series("loss", losses)).group_by("session")
    expected = by_session.agg(pl.col("loss").mean()).get_column("loss").mean()
    own = scores.filter(task="release-transfer", forecaster="pca").row(0, named=True)
    assert own["pinball"] == pytest.approx(expected)
    assert own["forecasts"] == forecasts.height
    assert own["sessions"] == forecasts.get_column("session").n_unique()
    for row in scores.iter_rows(named=True):
        assert row["coverage_80"] == pytest.approx(0.8, abs=0.06)
        assert row["coverage_95"] == pytest.approx(0.95, abs=0.04)
        assert row["width_50"] < row["width_80"] < row["width_95"]


def test_learning_from_content_beats_the_volatility_alone(compared: Runner) -> None:
    tests = _read(compared, "forecast_tests", task="release-transfer", loss="pinball")
    volatility = tests.filter(forecaster="volatility", against="features").row(0, named=True)
    assert volatility["difference"] > 0 and volatility["p_value"] < 0.01
    pairs = tests.filter(test="diebold_mariano").select("forecaster", "against").rows()
    assert set(pairs) == {
        ("autoencoder", "features"),
        ("pca", "features"),
        ("volatility", "features"),
        ("autoencoder_seed_1", "features"),
        ("autoencoder", "pca"),
        ("autoencoder", "volatility"),
    }
    confidence = dict(
        tests.filter(test="confidence_set").select("forecaster", "p_value").iter_rows()
    )
    assert set(confidence) == {"features", "autoencoder", "pca", "volatility"}
    assert max(confidence.values()) == 1.0
    assert confidence["volatility"] < 0.1


def test_coverage_is_tested_overall_and_in_every_calibration_group(compared: Runner) -> None:
    tests = _read(compared, "coverage_tests", task="release-transfer", forecaster="features")
    overall = tests.filter(pl.col("role").is_null())
    assert overall.get_column("nominal").to_list() == [0.5, 0.8, 0.9, 0.95]
    groups = tests.filter(pl.col("role").is_not_null(), nominal=0.8)
    assert groups.get_column("forecasts").sum() == overall.item(1, "forecasts")
    assert groups.select("vix_tercile", "event_class", "size_group", "role").is_unique().all()


def test_a_finished_run_is_current_and_a_forecaster_goes_stale_alone(compared: Runner) -> None:
    for step in STEPS:
        assert compared.run(step, _runs(step)).computed == []
    tuning = compared.registry["forecast_tuning"]
    more = replace(FORECASTERS["pca"], trials=(*FORECASTERS["pca"].trials, Trial({"size": 2})))
    with pytest.MonkeyPatch.context() as patch:
        patch.setitem(forecasters.FORECASTERS, "pca", more)
        assert compared.is_stale(tuning, "full-release-transfer-2020-pca")
        assert not compared.is_stale(tuning, "full-release-transfer-2020-features")


def test_the_report_states_the_comparison(
    compared: Runner, monkeypatch: pytest.MonkeyPatch
) -> None:
    listed = _runs("forecasts")
    whole = comparison_report(
        compared.context.tables, [Span(CORPUS, task, WALK_FORWARD_SPAN) for task in COMPARED]
    )
    report, manifest = whole.split("## Run manifest\n\n")
    test = _read(
        compared, "forecast_tests", task="release-transfer", loss="pinball",
        forecaster="autoencoder", against="features",
    ).row(0, named=True)  # fmt: skip

    assert report.startswith("# LightGBM with and without an autoencoder\n")
    assert "## Transfer at the Release moment (the primary comparison)" in report
    assert (
        f"{abs(test['relative']):.2%} {'lower' if test['difference'] < 0 else 'higher'}" in report
    )
    assert "Forecasts of 2020 to 2021" in report
    # Learning from the content lowers the baseline's loss, which the report says of both versions.
    own = _read(compared, "forecast_scores", task="release-transfer", split="all")
    loss = dict(own.select("forecaster", "pinball").iter_rows())
    for version, where in (("features", "features"), ("autoencoder", "autoencoder's values")):
        gained = loss[version] / loss["volatility"] - 1
        assert gained < 0 and f"by {gained:+.2%} on the {where} (p" in report
    assert report.count("Trained with 2 different seeds") == 1 and "seed 1" not in report
    # The tasks not compared yet are left out.
    assert "Drift over 5 sessions at Post-reaction" in report
    assert "Drift over 20 sessions" not in report and "before the Event" not in report
    assert "| Autoencoder, 24 values |" in report and "| Role customer |" in report
    lines = [line for line in report.splitlines() if line.startswith("|")]
    assert all(line.endswith("|") for line in lines) and "None" not in report

    # The report names the code, the data and the libraries it rests on.
    record = json.loads(manifest.removeprefix("```json\n").removesuffix("\n```\n"))
    assert record["corpus"] == CORPUS and "lightgbm" not in record["inputs"]
    assert {"events", "outcomes", "forecasts", "forecast_tests"} <= set(record["inputs"])
    assert {"code_commit", "created_at", "libraries"} <= set(record)

    from disprop.cli import app

    monkeypatch.setenv("DISPROP_DATA_DIR", str(compared.context.settings.data_dir))
    monkeypatch.setenv("DISPROP_CORPUS", CORPUS)
    shown = CliRunner().invoke(app, ["forecast", "report"])
    assert shown.exit_code == 0 and shown.stdout.startswith(report)
    # Comparing again computes nothing and prints the same. The made-up outcomes do not come from
    # their step, as if the store had moved on since: they are kept, and the command says so.
    tables = compared.context.tables
    written = [tables.written_at("outcomes", CORPUS), tables.written_at("forecasts", listed[0])]
    again = CliRunner().invoke(app, ["forecast", "compare", "--task", "release-transfer"])
    assert again.exit_code == 0 and again.stdout.startswith(report)
    assert "outcomes: kept as built" in again.stderr and "event_pairs" not in again.stderr
    assert written == [
        tables.written_at("outcomes", CORPUS),
        tables.written_at("forecasts", listed[0]),
    ]
    # A comparison its forecasts or its code have outgrown is left out rather than mixed in.
    drift = Span(CORPUS, COMPARED[1], WALK_FORWARD_SPAN).partition
    tables.write("forecast_tests", drift, tables.read("forecast_tests", [drift]), "outgrown")
    partly = CliRunner().invoke(app, ["forecast", "report"])
    assert partly.exit_code == 0 and "Drift" not in partly.stdout.split("## Run manifest")[0]
    assert "post_reaction-drift_5: left out" in partly.stderr
    compared.run("forecast_tests", [drift])
    closed = CliRunner().invoke(app, ["forecast", "compare", "--holdout"])
    assert closed.exit_code == 1 and "final-holdout" in closed.output
    monkeypatch.setenv("DISPROP_CORPUS", "gold")
    missing = CliRunner().invoke(app, ["forecast", "report"])
    assert missing.exit_code == 1 and "no comparison of the gold corpus yet" in missing.output


def test_the_ablations_show_what_each_part_is_worth(compared: Runner) -> None:
    tests = _read(compared, "forecast_tests", ABLATIONS, task="release-transfer", loss="pinball")
    lost = {
        row["forecaster"]: row for row in tests.filter(test="diebold_mariano").iter_rows(named=True)
    }
    assert set(lost) == {name for name in SUITES[ABLATIONS] if name != "source_correlation"} - {
        "features"
    }
    # The outcomes' sign is set by the role, which only the extracted Links tell.
    for name in ("industry_network", "baseline_networks", "volatility", "industry_transfer"):
        assert lost[name]["difference"] > 0 and lost[name]["p_value"] < 0.01, name
    # SUE repeats what the statements say here, so neither content ablation loses much.
    for name in ("no_statements", "sentiment"):
        assert abs(lost[name]["relative"]) < 0.02
    # The theory's interactions hold the truth here, so the linear twin finds it.
    assert lost["linear"]["relative"] < 0.02
    drift = _read(compared, "forecast_tests", ABLATIONS, task="post_reaction-drift_5")
    assert "source_correlation" in drift.get_column("forecaster")


def test_attributions_add_up_to_the_forecast(compared: Runner) -> None:
    runs = [Run(CORPUS, PRIMARY, period, FORECASTERS["features"]).partition
            for period in WALK_FORWARD]  # fmt: skip
    for step in ("forecast_attributions", "feature_importance"):
        compared.run(step, runs)
    tables = compared.context.tables
    keys = ["event_id", "cik", "role"]
    explained = tables.read("forecast_attributions", runs).join(
        tables.read("forecasts", runs), on=keys
    )
    groups = [f"median_{group}" for group in ("regime", "source", "content", "target", "link")]
    total = explained.select(pl.sum_horizontal("median_base", *groups)).to_series()
    # The rearranged median is the median booster's own forecast unless the quantiles crossed.
    same = (total - explained.get_column("q50")).abs() < 1e-6
    assert same.to_numpy().mean() > 0.9
    assert not explained.get_column("median_prices").to_numpy().any()
    first = explained.get_column("top").list.first().struct.unnest()
    assert set(first.get_column("group").unique()) & {"content", "link"}
    importance = tables.read("feature_importance", runs).filter(period="2021")
    assert importance.item(0, "feature").startswith(("net_demand", "tone_demand", "role_", "sue"))


def test_portfolio_ranges_cover_the_days_impact(compared: Runner) -> None:
    release = task_named("release-source_reaction")
    runs = [Run(CORPUS, release, period, FORECASTERS["features"]).partition
            for period in WALK_FORWARD]  # fmt: skip
    compared.run("forecast_tuning", runs)
    compared.run("forecasts", runs)
    partition = f"{CORPUS}-{WALK_FORWARD_SPAN}"
    compared.run("portfolio_ranges", [partition])
    compared.run("portfolio_coverage", [partition])
    tables = compared.context.tables
    ranges = tables.read("portfolio_ranges", [partition])
    assert set(ranges.get_column("session").dt.year()) == {2021}
    assert (ranges.get_column("lower_95") <= ranges.get_column("lower_80")).all()
    coverage = tables.read("portfolio_coverage", [partition]).filter(nominal=0.8)
    assert set(coverage.get_column("family")) == {"random", "index"}
    # Some sixty sessions of two dozen firms: `test_portfolio_coverage` measures the coverage.
    assert coverage.get_column("coverage").is_between(0.65, 0.95).all()

    from disprop.forecast.ablation_report import ablation_report

    spans = [Span(CORPUS, task, WALK_FORWARD_SPAN, ABLATIONS) for task in COMPARED]
    report = ablation_report(tables, spans)
    assert "**Content:** the main model has a significantly lower loss than" in report
    assert "## Portfolio Impact ranges (H4c)" in report and "### What moves the forecasts" in report
    lines = [line for line in report.splitlines() if line.startswith("|")]
    assert all(line.endswith("|") for line in lines) and "None" not in report


def test_a_difference_shows_with_its_direction() -> None:
    rng = np.random.default_rng(13)
    base = rng.gamma(4.0, 1.0, 800)
    losses = {
        "features": base,
        "autoencoder": base * 0.97 + rng.normal(0, 0.05, 800),
        "pca": base * 1.03 + rng.normal(0, 0.05, 800),
    }
    found = comparisons({"pinball": losses}, horizon=1)
    pairs = {
        (row["forecaster"], row["against"]): row
        for row in found.filter(test="diebold_mariano").iter_rows(named=True)
    }
    better = pairs["autoencoder", "features"]
    assert better["relative"] == pytest.approx(-0.03, abs=0.01) and better["p_value"] < 0.001
    assert pairs["pca", "features"]["difference"] > 0
    assert pairs["autoencoder", "pca"]["statistic"] < 0
    confidence = found.filter(test="confidence_set")
    kept = confidence.filter(pl.col("p_value") > 0.1).get_column("forecaster").to_list()
    assert kept == ["autoencoder"]
