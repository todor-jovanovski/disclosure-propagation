"""The comparison of LightGBM with and without an autoencoder, as a Markdown report (ADR-0027).

It reads only what the comparison steps wrote, so it reports whichever tasks have been compared,
the primary one first, and ends with its Run manifest.
"""

import json
from collections.abc import Sequence
from importlib.metadata import version

import polars as pl

from disprop.forecast.comparison import Span
from disprop.forecast.forecasters import (
    AUTOENCODER,
    FEATURES,
    FORECASTERS,
    PCA,
    VOLATILITY,
    forecasters_of,
)
from disprop.forecast.tasks import PRIMARY, TASKS, ForecastTask, Moment
from disprop.forecast.walkforward import HOLDOUT
from disprop.manifest import run_manifest
from disprop.tables import Tables

SIGNIFICANCE = 0.05
CONFIDENCE_SET_SIZE = 0.1
BASIS_POINTS = 10_000

_MOMENTS = {
    Moment.PRE_EVENT: "before the Event",
    Moment.RELEASE: "at the Release moment",
    Moment.POST_REACTION: "at Post-reaction",
}
_OUTCOMES = {
    "source_reaction": "The Source's reaction",
    "transfer": "Transfer",
    "drift_5": "Drift over 5 sessions",
    "drift_20": "Drift over 20 sessions",
}
_SPLITS = {
    "year": "Year",
    "vix_tercile": "VIX tercile",
    "event_class": "Event class",
    "size_group": "Size tercile",
    "role": "Role",
}
# The forecasters that stand for themselves, not for another seed.
_RIVALS = tuple(one for one in FORECASTERS.values() if one.follows is None)
_COMPRESSIONS = {AUTOENCODER.name: "Autoencoder", PCA.name: "PCA"}


class NothingComparedError(RuntimeError):
    """No task's forecasts have been compared yet."""


def task_title(task: ForecastTask) -> str:
    return f"{_OUTCOMES[task.outcome]} {_MOMENTS[task.moment]}"


def _table(header: Sequence[str], rows: Sequence[Sequence[str]]) -> str:
    lines = [header, ["---", *["---:"] * (len(header) - 1)], *rows]
    return "\n".join("| " + " | ".join(line) + " |" for line in lines)


def _p(value: float) -> str:
    return "p < 0.001" if value < 0.001 else f"p = {value:.3f}"


def _basis_points(loss: float) -> str:
    return f"{loss * BASIS_POINTS:.2f}"


def _change(share: float) -> str:
    return f"{share:+.2%}"


def _overall(scores: pl.DataFrame, forecaster: str) -> dict[str, float]:
    rows = scores.filter(pl.col("forecaster") == forecaster, pl.col("split") == "all")
    return rows.row(0, named=True)


def _test(tests: pl.DataFrame, forecaster: str, against: str) -> dict[str, float]:
    rows = tests.filter(
        pl.col("test") == "diebold_mariano",
        pl.col("loss") == "pinball",
        pl.col("forecaster") == forecaster,
        pl.col("against") == against,
    )
    return rows.row(0, named=True)


def verdict(scores: pl.DataFrame, tests: pl.DataFrame) -> str:
    """What the task's comparison of the autoencoder with the features says, in one sentence."""
    test = _test(tests, AUTOENCODER.name, FEATURES.name)
    counted = _overall(scores, AUTOENCODER.name)
    if test["p_value"] >= SIGNIFICANCE:
        result = "No detectable difference"
    elif test["difference"] < 0:
        result = "The autoencoder helps"
    else:
        result = "The autoencoder costs accuracy"
    direction = "lower" if test["difference"] < 0 else "higher"
    return (
        f"**{result}:** with it the mean pinball loss is {abs(test['relative']):.2%} {direction} "
        f"than on the features themselves ({_p(test['p_value'])}, two-sided Diebold-Mariano test "
        f"over {counted['sessions']:,} sessions with {counted['forecasts']:,} forecasts)."
    )


def _against_volatility(tests: pl.DataFrame) -> str:
    """What either version gains on the forecast that learns nothing, without which the better of
    two versions may still have learnt nothing."""
    baseline = _test(tests, VOLATILITY.name, FEATURES.name)
    latent = _test(tests, AUTOENCODER.name, VOLATILITY.name)
    # The first test is of the baseline against the features; here it reads the other way round.
    plain = 1 / (1 + baseline["relative"]) - 1
    return (
        "Against the firm's volatility alone, a forecast that learns nothing, LightGBM changes the "
        f"loss by {_change(plain)} on the features ({_p(baseline['p_value'])}) and by "
        f"{_change(latent['relative'])} on the autoencoder's values ({_p(latent['p_value'])}); a "
        "version that does not lower it has learnt nothing of use."
    )


def _other_seeds(tests: pl.DataFrame) -> str:
    """How far the autoencoder's difference moves with its seed alone."""
    others = [one.name for one in FORECASTERS.values() if one.follows == AUTOENCODER.name]
    names = [AUTOENCODER.name, *others]
    changes = [_test(tests, name, FEATURES.name)["relative"] for name in names]
    return (
        f"Trained with {len(names)} different seeds and the same settings, the autoencoder "
        f"changes the loss by {_change(min(changes))} to {_change(max(changes))}."
    )


def _losses(scores: pl.DataFrame, tests: pl.DataFrame) -> str:
    confidence = dict(
        tests.filter(pl.col("test") == "confidence_set", pl.col("loss") == "pinball")
        .select("forecaster", "p_value")
        .iter_rows()
    )
    rows = []
    for forecaster in _RIVALS:
        score = _overall(scores, forecaster.name)
        against = ["", ""]
        if forecaster.name != FEATURES.name:
            test = _test(tests, forecaster.name, FEATURES.name)
            against = [_change(test["relative"]), _p(test["p_value"])]
        rows.append(
            [
                forecaster.title,
                _basis_points(score["pinball"]),
                *against,
                "yes" if confidence[forecaster.name] > CONFIDENCE_SET_SIZE else "no",
                _basis_points(score["score_80"]),
                f"{score['coverage_80']:.1%}",
                f"{score['width_80']:.2%}",
                f"{score['coverage_95']:.1%}",
                f"{score['width_95']:.2%}",
            ]
        )
    return _table(
        [
            "Version",
            "Pinball loss (bp)",
            "Against the features",
            "Test",
            "In the 90% confidence set",
            "Interval score, 80% (bp)",
            "Coverage, 80% range",
            "Width",
            "Coverage, 95% range",
            "Width",
        ],
        rows,
    )


def _splits(scores: pl.DataFrame) -> str:
    """The pinball loss of the two compressions against the features, by each split."""
    wide = scores.pivot(on="forecaster", index=["split", "part", "forecasts"], values="pinball")
    rows = []
    for split, label in _SPLITS.items():
        for part in wide.filter(pl.col("split") == split).sort("part").iter_rows(named=True):
            plain = part[FEATURES.name]
            rows.append(
                [
                    f"{label} {part['part'].replace('_', ' ')}",
                    f"{part['forecasts']:,}",
                    _basis_points(plain),
                    _change(part[AUTOENCODER.name] / plain - 1),
                    _change(part[PCA.name] / plain - 1),
                    _change(part[VOLATILITY.name] / plain - 1),
                ]
            )
    header = ["Part", "Forecasts", "Features (bp)", "Autoencoder", "PCA", "Volatility alone"]
    return _table(header, rows)


def _compression(tuning: pl.DataFrame) -> str:
    """The share of the features' variance each compression kept in the tuning years, by feature
    group and number of values, averaged over the test periods."""
    kept = (
        tuning.filter(pl.col("forecaster").is_in(list(_COMPRESSIONS)))
        .unique(["forecaster", "period", "columns"])
        .explode("variance_kept")
        .unnest("variance_kept")
        .group_by("forecaster", "columns", "group")
        .agg(pl.col("share").mean())
    )
    groups = ["all", *sorted(set(kept.get_column("group").to_list()) - {"all"})]
    rows = []
    for name, label in _COMPRESSIONS.items():
        for (size,), shares in sorted(
            kept.filter(pl.col("forecaster") == name).partition_by("columns", as_dict=True).items()
        ):
            of = dict(shares.select("group", "share").iter_rows())
            rows.append([f"{label}, {size} values", *(f"{of[group]:.0%}" for group in groups)])
    return _table(["Compression", *(group.capitalize() for group in groups)], rows)


def _settings(tuning: pl.DataFrame) -> str:
    """The trial chosen for each test period."""
    rows = []
    for chosen in tuning.filter("chosen").sort("period", "forecaster").iter_rows(named=True):
        params = json.loads(chosen["model"]).get("params")
        if params is None:
            continue
        rounds = json.loads(chosen["settled"])["rounds"]
        rows.append(
            [
                f"{chosen['period']}, {FORECASTERS[chosen['forecaster']].title}",
                str(chosen["columns"]),
                str(params["num_leaves"]),
                f"{params['min_data_in_leaf']:,}",
                f"{params['feature_fraction']:.0%}",
                f"{min(rounds)} to {max(rounds)}",
                _basis_points(chosen["loss"]),
            ]
        )
    header = [
        "Test period and version",
        "Columns read",
        "Leaves",
        "Smallest leaf",
        "Columns a tree",
        "Boosting rounds",
        "Tuning loss (bp)",
    ]
    return _table(header, rows)


def comparison_report(tables: Tables, corpus: str, span: str) -> str:
    """The report over the tasks compared so far, the primary one in full."""
    compared: list[tuple[ForecastTask, pl.DataFrame, pl.DataFrame]] = []
    for task in TASKS:
        partition = Span(corpus, task, span).partition
        if not (
            tables.exists("forecast_scores", partition)
            and tables.exists("forecast_tests", partition)
        ):
            continue
        scores = tables.read("forecast_scores", [partition])
        if scores.height:
            compared.append((task, scores, tables.read("forecast_tests", [partition])))
    if not compared:
        raise NothingComparedError(
            f"no comparison of the {corpus} corpus yet: run `disprop forecast compare` first "
            "(docs/gpu-run.md)"
        )
    years = compared[0][1].filter(pl.col("split") == "year").get_column("part").sort()
    sections = [
        "# LightGBM with and without an autoencoder",
        "Both versions forecast the same outcomes of the same Events with the same model. One "
        "reads the features, the other the values into which an autoencoder, pretrained on earlier "
        f"years' features alone, compresses them. {_periods(span, years[0], years[-1])} Losses are "
        "in basis points of return, averaged within each session first; lower is better, and so "
        "is a negative change.",
        "## Every outcome",
        _table(
            ["Outcome", "Forecasts", "Features (bp)", "Autoencoder", "Test", "PCA", "Test"],
            [_summary(task, scores, tests) for task, scores, tests in compared],
        ),
    ]
    for task, scores, tests in compared:
        partition = Span(corpus, task, span)
        tuning = tables.read(
            "forecast_tuning", [run for one in _RIVALS for run in partition.runs(one)]
        )
        primary = " (the primary comparison)" if task == PRIMARY else ""
        sections += [
            f"## {task_title(task)}{primary}",
            verdict(scores, tests),
            _against_volatility(tests),
            *([_other_seeds(tests)] if task == PRIMARY else []),
            _losses(scores, tests),
            "### By part",
            "VIX terciles run from the calmest sessions up, size terciles from the smallest firms; "
            "0 is unknown.",
            _splits(scores),
            "### What the compressed values keep of the features' variance",
            "Measured on each tuning year, which the compression had not seen; negative where it "
            "returns a group of features worse than their mean would.",
            _compression(tuning),
            "### Settings chosen on each tuning year",
            _settings(tuning),
        ]
    sections += [
        "## Run manifest",
        _manifest(tables, corpus, span, [task for task, *_ in compared]),
    ]
    return "\n\n".join(sections) + "\n"


def _periods(span: str, first: str, last: str) -> str:
    if span == HOLDOUT.name:
        return (
            f"The Final holdout, from {HOLDOUT.start:%-d %B %Y}, forecast by models trained "
            "before it."
        )
    return f"Forecasts of {first} to {last}, each year's by models trained on the years before it."


def _manifest(tables: Tables, corpus: str, span: str, tasks: Sequence[ForecastTask]) -> str:
    """The code, the data and the libraries behind the report, as JSON."""
    spans = [Span(corpus, task, span) for task in tasks]
    forecasts = [
        run for one in spans for each in forecasters_of(one.task) for run in one.runs(each)
    ]
    compared = [one.partition for one in spans]
    manifest = run_manifest(
        tables,
        {
            **{dataset: [corpus] for dataset in ("events", "outcomes", "pair_features")},
            "forecasts": forecasts,
            "forecast_scores": compared,
            "forecast_tests": compared,
        },
        corpus=corpus,
        libraries={
            library: version(library)
            for library in sorted({"numpy", *(name for one in _RIVALS for name in one.libraries)})
        },
    )
    return f"```json\n{json.dumps(manifest, indent=2)}\n```"


def _summary(task: ForecastTask, scores: pl.DataFrame, tests: pl.DataFrame) -> list[str]:
    plain = _overall(scores, FEATURES.name)
    cells = [task_title(task), f"{plain['forecasts']:,}", _basis_points(plain["pinball"])]
    for forecaster in (AUTOENCODER, PCA):
        test = _test(tests, forecaster.name, FEATURES.name)
        cells += [_change(test["relative"]), _p(test["p_value"])]
    return cells
