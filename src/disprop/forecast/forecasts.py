"""The walk-forward forecasts as pipeline steps (spec 11.3, 13).

A partition is one forecaster's forecasts of one task over one test period: a year of the
walk-forward evaluation, or the Final holdout once it is opened. `forecast_tuning` scores the
forecaster's trials on the period's tuning year, and `forecasts` fits the best one on all the
fitting years and forecasts the period, so a run interrupted at any point goes on from the last
partition written, and every trial's loss stays on record. The primary task comes first.

Both read outcomes joined to Events, so they refuse to run before the Pre-registration tag. A
corpus without three years of Events before a period, as the development sample's, has empty
partitions for it.
"""

import json
from dataclasses import dataclass, replace
from typing import Any

import polars as pl

from disprop import checks
from disprop.forecast.forecasters import FORECASTERS, Forecaster, Trial, forecasters_of
from disprop.forecast.models import LEVELS
from disprop.forecast.rows import ROW_INPUTS, ForecastRows, Sample, load_rows, row_reads
from disprop.forecast.tasks import TASKS, ForecastTask, task_named
from disprop.forecast.walkforward import (
    HOLDOUT,
    RANGES,
    WALK_FORWARD,
    Fold,
    Period,
    best,
    fold_of,
    forecast,
    tune,
)
from disprop.pipeline import Context, Read, Step
from disprop.preregistration import is_opened

_KEYS: dict[str, pl.DataType] = {
    "task": pl.String(),
    "forecaster": pl.String(),
    "period": pl.String(),
}

FORECAST_TUNING_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "trial": pl.Int32(),
    # The trial's settings and what its model settled on the tuning year, as JSON.
    "representation": pl.String(),
    "model": pl.String(),
    "settled": pl.String(),
    # The mean over the tuning year's sessions of their mean pinball loss; the lowest is chosen.
    "loss": pl.Float64(),
    "chosen": pl.Boolean(),
    # How many columns the model read, for a compression its number of values.
    "columns": pl.Int32(),
    # The share of the tuning year's feature variance a compression keeps, per feature group and
    # in all; empty for a representation that loses none.
    "variance_kept": pl.List(pl.Struct({"group": pl.String(), "share": pl.Float64()})),
}

QUANTILE_COLUMNS = tuple(f"q{round(level * 100):02d}" for level in LEVELS)
FORECASTS_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "role": pl.String(),
    "day0": pl.Date(),
    # The session the forecast is made for, its ordinal and that of the outcome's last session.
    "session": pl.Date(),
    "ordinal": pl.Int64(),
    "resolved": pl.Int64(),
    # The Calibration group, with the role.
    "vix_tercile": pl.Int8(),
    "event_class": pl.String(),
    "size_group": pl.Int8(),
    "outcome": pl.Float64(),
    **{name: pl.Float64() for name in QUANTILE_COLUMNS},
    **{
        f"{end}_{round(coverage * 100)}": pl.Float64()
        for coverage in RANGES
        for end in ("lower", "upper")
    },
}


def periods() -> tuple[Period, ...]:
    """The test periods open to evaluation: the Final holdout only once its tag exists."""
    return (*WALK_FORWARD, HOLDOUT) if is_opened() else WALK_FORWARD


@dataclass(frozen=True)
class Run:
    """What one partition computes."""

    corpus: str
    task: ForecastTask
    period: Period
    forecaster: Forecaster

    @property
    def partition(self) -> str:
        return f"{self.corpus}-{self.task.name}-{self.period.name}-{self.forecaster.name}"

    @classmethod
    def of(cls, partition: str) -> "Run":
        corpus, moment, outcome, period, forecaster = partition.split("-")
        return cls(
            corpus,
            task_named(f"{moment}-{outcome}"),
            next(known for known in (*WALK_FORWARD, HOLDOUT) if known.name == period),
            FORECASTERS[forecaster],
        )

    @property
    def tuning(self) -> str:
        """The `forecast_tuning` partition whose chosen trial it takes: its own, or that of the
        forecaster it follows."""
        leader = self.forecaster.follows
        return (
            self.partition
            if leader is None
            else replace(self, forecaster=FORECASTERS[leader]).partition
        )

    @property
    def keys(self) -> dict[str, str]:
        return {
            "task": self.task.name,
            "forecaster": self.forecaster.name,
            "period": self.period.name,
        }


def _runs(context: Context) -> list[Run]:
    return [
        Run(context.settings.corpus, task, period, forecaster)
        for task in TASKS
        for period in periods()
        for forecaster in forecasters_of(task)
    ]


def forecast_partitions(context: Context) -> list[str]:
    return [run.partition for run in _runs(context)]


def tuning_partitions(context: Context) -> list[str]:
    """Those of the forecasters that tune their own trials."""
    return [run.partition for run in _runs(context) if run.forecaster.follows is None]


def load_fold(context: Context, run: Run) -> tuple[ForecastRows, Fold | None]:
    """The rows a run learns from and forecasts, and how they split."""
    sample = Sample.HOLDOUT if run.period == HOLDOUT else Sample.WALK_FORWARD
    rows = load_rows(context, run.corpus, run.task, sample)
    if rows.frame.is_empty():
        return rows, None
    sessions = rows.frame.get_column("session").to_list()
    return rows, fold_of(run.period, sessions, rows.frame.get_column("ordinal").to_numpy())


def chosen_settings(context: Context, run: Run) -> tuple[Trial, dict[str, Any]] | None:
    """The trial a run's tuning chose, with what its model settled; None where nothing was tuned."""
    tuning = context.tables.read("forecast_tuning", [run.tuning]).filter("chosen")
    if tuning.is_empty():
        return None
    chosen = tuning.row(0, named=True)
    trial = Trial(json.loads(chosen["representation"]), json.loads(chosen["model"]))
    return trial, json.loads(chosen["settled"])


def _forecast_tuning(context: Context, partition: str) -> pl.DataFrame:
    run = Run.of(partition)
    rows, fold = load_fold(context, run)
    if fold is None:
        return pl.DataFrame(schema=FORECAST_TUNING_SCHEMA)
    results = tune(run.forecaster, rows, fold)
    chosen = best(results)
    return pl.DataFrame(
        [
            {
                **run.keys,
                "trial": number,
                "representation": json.dumps(dict(result.trial.representation)),
                "model": json.dumps(dict(result.trial.model)),
                "settled": json.dumps(dict(result.settled)),
                "loss": result.loss,
                "chosen": number == chosen,
                "columns": result.columns,
                "variance_kept": [
                    {"group": group, "share": share}
                    for group, share in result.variance_kept.items()
                ],
            }
            for number, result in enumerate(results)
        ],
        schema=FORECAST_TUNING_SCHEMA,
    )


def _forecasts(context: Context, partition: str) -> pl.DataFrame:
    run = Run.of(partition)
    chosen = chosen_settings(context, run)
    rows, fold = load_fold(context, run)
    if fold is None or chosen is None:
        return pl.DataFrame(schema=FORECASTS_SCHEMA)
    made = forecast(run.forecaster, *chosen, rows, fold)
    return (
        made.with_columns(pl.lit(value).alias(name) for name, value in run.keys.items())
        .select(FORECASTS_SCHEMA.keys())
        .cast(pl.Schema(FORECASTS_SCHEMA))
    )


def _tuning_reads(_: Context, partition: str) -> dict[str, Read]:
    run = Run.of(partition)
    return row_reads(run.corpus, run.task)


def _configuration(partition: str) -> dict[str, object]:
    return Run.of(partition).forecaster.configuration()


FORECAST_TUNING = Step(
    name="forecast_tuning",
    version="1",
    compute=_forecast_tuning,
    partitions=tuning_partitions,
    inputs=ROW_INPUTS,
    reads=_tuning_reads,
    partition_parameters=_configuration,
    checks=(
        checks.schema(FORECAST_TUNING_SCHEMA),
        checks.not_null("trial", "loss", "chosen", "settled", "columns"),
        checks.unique("trial"),
    ),
)

FORECASTS = Step(
    name="forecasts",
    version="1",
    compute=_forecasts,
    partitions=forecast_partitions,
    inputs=(*ROW_INPUTS, "forecast_tuning"),
    reads=lambda context, partition: {
        **_tuning_reads(context, partition),
        "forecast_tuning": [Run.of(partition).tuning],
    },
    partition_parameters=_configuration,
    checks=(
        checks.schema(FORECASTS_SCHEMA),
        checks.not_null(*(name for name in FORECASTS_SCHEMA)),
        checks.unique("event_id", "cik", "role"),
    ),
)

STEPS = (FORECAST_TUNING, FORECASTS)
