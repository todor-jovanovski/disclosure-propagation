"""Why a forecast is what it is: TreeSHAP attributions of the main forecaster (spec 11.3, 14).

TreeSHAP (Lundberg et al. 2020) splits a tree model's forecast into one contribution per feature
that add up, with the model's mean forecast, to the forecast itself. Each forecast of the main
forecaster is split twice: its median, the Expected impact, and its 10-90% width before
calibration, which says what makes a range wide. Contributions are in returns, like the forecast.

- `forecast_attributions`: every forecast with the sum of each feature group's contributions and
  its largest single ones, which the app shows beside the range.
- `feature_importance`: each feature's mean absolute contribution over a sample of a period's
  forecasts, for the thesis.

Both fit the forecaster again with the settings already chosen, which gives the same model.
"""

from collections.abc import Iterator

import numpy as np
import polars as pl

from disprop import checks
from disprop.forecast.forecasters import FEATURES
from disprop.forecast.forecasts import Run, chosen_settings, load_fold, periods
from disprop.forecast.models import LEVELS, BoostedQuantiles
from disprop.forecast.rows import ROW_INPUTS, row_reads
from disprop.forecast.tasks import TASKS
from disprop.forecast.walkforward import fitted, units_of_return
from disprop.pipeline import Context, Read, Step

GROUPS = ("regime", "source", "content", "target", "link", "prices")
# How many single features a forecast names.
TOP = 6
# Forecasts attributed at once: each holds one number per feature and level.
CHUNK = 8_192
IMPORTANCE_SAMPLE = 20_000
_LOW, _MEDIAN, _HIGH = (LEVELS.index(level) for level in (0.1, 0.5, 0.9))

_KEYS: dict[str, pl.DataType] = {"task": pl.String(), "period": pl.String()}
FORECAST_ATTRIBUTIONS_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "role": pl.String(),
    # The model's mean forecast, from which the contributions start.
    "median_base": pl.Float64(),
    "width_base": pl.Float64(),
    # Zero for a group the task does not know.
    **{f"{part}_{group}": pl.Float64() for part in ("median", "width") for group in GROUPS},
    # The features that move the median most, largest first, with their value and contributions.
    "top": pl.List(
        pl.Struct(
            {
                "feature": pl.String(),
                "group": pl.String(),
                "value": pl.Float64(),
                "median": pl.Float64(),
                "width": pl.Float64(),
            }
        )
    ),
}
FEATURE_IMPORTANCE_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "feature": pl.String(),
    "group": pl.String(),
    "median": pl.Float64(),
    "width": pl.Float64(),
    "forecasts": pl.UInt32(),
}


def contributions(
    model: BoostedQuantiles, features: np.ndarray, units: np.ndarray
) -> Iterator[tuple[slice, np.ndarray, np.ndarray]]:
    """Each chunk of rows with its contributions to the median and to the width in returns: one
    column per feature and, last, the model's mean forecast."""
    for start in range(0, len(features), CHUNK):
        part = slice(start, min(start + CHUNK, len(features)))
        low, median, high = (
            np.asarray(model.boosters[level].predict(features[part], pred_contrib=True))
            for level in (_LOW, _MEDIAN, _HIGH)
        )
        scale = units[part, None]
        yield part, median * scale, (high - low) * scale


def attributions(
    keys: pl.DataFrame,
    names: list[str],
    groups: list[str],
    features: np.ndarray,
    units: np.ndarray,
    model: BoostedQuantiles,
) -> pl.DataFrame:
    """The attributions of each forecast of `keys` (`event_id`, `cik`, `role`), in their order."""
    labels = np.array(groups)
    parts = []
    for part, median, width in contributions(model, features, units):
        columns: dict[str, object] = {
            "median_base": median[:, -1],
            "width_base": width[:, -1],
        }
        for group in GROUPS:
            members = np.flatnonzero(labels == group)
            columns[f"median_{group}"] = median[:, members].sum(axis=1)
            columns[f"width_{group}"] = width[:, members].sum(axis=1)
        order = np.argsort(-np.abs(median[:, :-1]), axis=1)[:, :TOP]
        values = features[part]
        columns["top"] = [
            [
                {
                    "feature": names[index],
                    "group": groups[index],
                    "value": _known(values[row, index]),
                    "median": float(median[row, index]),
                    "width": float(width[row, index]),
                }
                for index in chosen
                if median[row, index] != 0
            ]
            for row, chosen in enumerate(order)
        ]
        schema = {name: FORECAST_ATTRIBUTIONS_SCHEMA[name] for name in columns}
        parts.append(keys[part].hstack(pl.DataFrame(columns, schema=schema)))
    return pl.concat(parts)


def _known(value: float) -> float | None:
    return None if np.isnan(value) else float(value)


def importance(
    names: list[str],
    groups: list[str],
    features: np.ndarray,
    units: np.ndarray,
    model: BoostedQuantiles,
) -> pl.DataFrame:
    """Each feature's mean absolute contribution over a sample of the rows."""
    if len(features) > IMPORTANCE_SAMPLE:
        drawn = np.random.default_rng(0).choice(len(features), IMPORTANCE_SAMPLE, replace=False)
        features, units = features[np.sort(drawn)], units[np.sort(drawn)]
    totals = np.zeros((2, len(names)))
    for _, median, width in contributions(model, features, units):
        totals += [np.abs(median[:, :-1]).sum(axis=0), np.abs(width[:, :-1]).sum(axis=0)]
    means = totals / len(features)
    return pl.DataFrame(
        {
            "feature": names,
            "group": groups,
            "median": means[0],
            "width": means[1],
            "forecasts": [len(features)] * len(names),
        }
    ).sort("median", "feature", descending=[True, False])


def _runs(context: Context) -> list[Run]:
    return [
        Run(context.settings.corpus, task, period, FEATURES)
        for task in TASKS
        for period in periods()
    ]


def _explained(context: Context, partition: str, schema: dict[str, pl.DataType]) -> pl.DataFrame:
    """One period's forecasts attributed, as the table of this schema."""
    run = Run.of(partition)
    chosen = chosen_settings(context, run)
    rows, fold = load_fold(context, run)
    if fold is None or chosen is None:
        return pl.DataFrame(schema=schema)
    read = FEATURES.reading.of(rows)
    _, model = fitted(FEATURES, *chosen, read.values, rows, fold)
    assert isinstance(model, BoostedQuantiles)
    units = units_of_return(rows.volatility, fold.fit)[fold.test]
    features = read.values[fold.test]
    if schema is FEATURE_IMPORTANCE_SCHEMA:
        found = importance(read.names, read.groups, features, units, model)
    else:
        keys = rows.frame[fold.test].select("event_id", "cik", "role")
        found = attributions(keys, read.names, read.groups, features, units, model)
    return (
        found.with_columns(
            pl.lit(run.task.name).alias("task"), pl.lit(run.period.name).alias("period")
        )
        .select(schema.keys())
        .cast(pl.Schema(schema))
    )


def _reads(_: Context, partition: str) -> dict[str, Read]:
    run = Run.of(partition)
    return {**row_reads(run.corpus, run.task), "forecast_tuning": [run.tuning]}


FORECAST_ATTRIBUTIONS = Step(
    name="forecast_attributions",
    version="1",
    compute=lambda context, partition: _explained(context, partition, FORECAST_ATTRIBUTIONS_SCHEMA),
    partitions=lambda context: [run.partition for run in _runs(context)],
    inputs=(*ROW_INPUTS, "forecast_tuning"),
    reads=_reads,
    partition_parameters=lambda partition: Run.of(partition).forecaster.configuration(),
    checks=(
        checks.schema(FORECAST_ATTRIBUTIONS_SCHEMA),
        checks.not_null(*FORECAST_ATTRIBUTIONS_SCHEMA),
        checks.unique("event_id", "cik", "role"),
    ),
)

FEATURE_IMPORTANCE = Step(
    name="feature_importance",
    version="1",
    compute=lambda context, partition: _explained(context, partition, FEATURE_IMPORTANCE_SCHEMA),
    partitions=lambda context: [run.partition for run in _runs(context)],
    inputs=(*ROW_INPUTS, "forecast_tuning"),
    reads=_reads,
    partition_parameters=lambda partition: Run.of(partition).forecaster.configuration(),
    checks=(
        checks.schema(FEATURE_IMPORTANCE_SCHEMA),
        checks.not_null(*FEATURE_IMPORTANCE_SCHEMA),
        checks.unique("feature"),
        checks.in_range("median", 0.0),
        checks.in_range("width", 0.0),
    ),
)

STEPS = (FORECAST_ATTRIBUTIONS, FEATURE_IMPORTANCE)
