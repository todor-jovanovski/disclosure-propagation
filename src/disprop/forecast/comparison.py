"""Forecasters scored and compared on the same forecasts (spec 13, ADR-0027).

A partition is one task and suite of forecasters over the walk-forward years together, or over the
Final holdout. Every forecaster has forecast the same rows, which is checked, so their losses pair
up. A session's forecasts share its news, so a loss is averaged within each session first, and a
mean loss is the mean of the sessions' (`evaluation`); coverage and width are shares and means of
the forecasts.

- `forecast_scores`: the pinball loss, and each range's interval score, width and coverage, over
  all forecasts and by year, VIX tercile, Event class, size tercile and role.
- `forecast_tests`: Diebold and Mariano's test of every forecaster against LightGBM on the features,
  and of the autoencoder's against principal components and the volatility baseline, two-sided, on
  the pinball loss and on the interval scores of the 80% and 95% ranges; and the Model Confidence
  Set over all but the autoencoder's other seeds. The comparison is decided on the pinball loss of
  the primary task.
- `coverage_tests`: whether each range keeps its coverage, over all forecasts and in every
  Calibration group.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

from disprop import checks
from disprop.forecast.evaluation import (
    diebold_mariano,
    interval_score,
    model_confidence_set,
    pinball_loss,
    session_coverage_test,
    session_means,
)
from disprop.forecast.forecasters import (
    AUTOENCODER,
    FEATURES,
    FORECASTERS,
    PCA,
    REPRESENTATIONS,
    SUITES,
    VOLATILITY,
    Forecaster,
    forecasters_of,
)
from disprop.forecast.forecasts import QUANTILE_COLUMNS, Run
from disprop.forecast.models import LEVELS
from disprop.forecast.tasks import TASKS, ForecastTask, task_named
from disprop.forecast.walkforward import GROUPS, HOLDOUT, RANGES, WALK_FORWARD, Period
from disprop.pipeline import Context, Read, Step
from disprop.preregistration import is_opened, require_frozen, require_opened

WALK_FORWARD_SPAN = "walk_forward"
# The losses forecasters are tested on: the quantiles' and the two ranges the product shows.
TESTED_LOSSES = ("pinball", "score_80", "score_95")
_PERCENTS = tuple(round(coverage * 100) for coverage in RANGES)

FORECAST_SCORES_SCHEMA: dict[str, pl.DataType] = {
    "task": pl.String(),
    "forecaster": pl.String(),
    # What the forecasts are split by (all, year or a Calibration group's part), and the part.
    "split": pl.String(),
    "part": pl.String(),
    "forecasts": pl.UInt32(),
    "sessions": pl.UInt32(),
    "pinball": pl.Float64(),
    **{
        f"{measure}_{percent}": pl.Float64()
        for percent in _PERCENTS
        for measure in ("score", "width", "coverage")
    },
}

FORECAST_TESTS_SCHEMA: dict[str, pl.DataType] = {
    "task": pl.String(),
    # diebold_mariano or confidence_set.
    "test": pl.String(),
    "loss": pl.String(),
    "forecaster": pl.String(),
    # The forecaster it is tested against; null for the Model Confidence Set.
    "against": pl.String(),
    "sessions": pl.UInt32(),
    # The mean loss less the other's, and that as a share of the other's; negative is better.
    "difference": pl.Float64(),
    "relative": pl.Float64(),
    "statistic": pl.Float64(),
    # Two-sided for a pair; a forecaster belongs to the 90% confidence set when its is above 0.1.
    "p_value": pl.Float64(),
}

COVERAGE_TESTS_SCHEMA: dict[str, pl.DataType] = {
    "task": pl.String(),
    "forecaster": pl.String(),
    "nominal": pl.Float64(),
    # The Calibration group; null for all forecasts together.
    "vix_tercile": pl.Int8(),
    "event_class": pl.String(),
    "size_group": pl.Int8(),
    "role": pl.String(),
    "forecasts": pl.UInt32(),
    "sessions": pl.UInt32(),
    "coverage": pl.Float64(),
    "coverage_p": pl.Float64(),
    "independence_p": pl.Float64(),
    "conditional_p": pl.Float64(),
}


@dataclass(frozen=True)
class Span:
    """What one partition compares: a suite's forecasts of a task over some periods."""

    corpus: str
    task: ForecastTask
    name: str
    suite: str = REPRESENTATIONS

    @property
    def partition(self) -> str:
        return f"{self.corpus}-{self.task.name}-{self.name}-{self.suite}"

    @classmethod
    def of(cls, partition: str) -> "Span":
        corpus, moment, outcome, name, suite = partition.split("-")
        return cls(corpus, task_named(f"{moment}-{outcome}"), name, suite)

    @property
    def forecasters(self) -> list[Forecaster]:
        return forecasters_of(self.task, self.suite)

    @property
    def periods(self) -> tuple[Period, ...]:
        return WALK_FORWARD if self.name == WALK_FORWARD_SPAN else (HOLDOUT,)

    def runs(self, forecaster: Forecaster) -> list[str]:
        """The partitions of one forecaster over the span's periods."""
        return [
            Run(self.corpus, self.task, period, forecaster).partition for period in self.periods
        ]


def with_losses(forecasts: pl.DataFrame) -> pl.DataFrame:
    """Each forecast with its `pinball` loss and, for every range, its `score`, `width` and
    whether it `covered`."""
    outcome = forecasts.get_column("outcome").to_numpy()
    columns: dict[str, np.ndarray] = {
        "pinball": pinball_loss(outcome, forecasts.select(QUANTILE_COLUMNS).to_numpy(), LEVELS)
    }
    for coverage, percent in zip(RANGES, _PERCENTS, strict=True):
        lower = forecasts.get_column(f"lower_{percent}").to_numpy()
        upper = forecasts.get_column(f"upper_{percent}").to_numpy()
        columns[f"score_{percent}"] = interval_score(outcome, lower, upper, 1 - coverage)
        columns[f"width_{percent}"] = upper - lower
        columns[f"covered_{percent}"] = (outcome >= lower) & (outcome <= upper)
    return forecasts.hstack(pl.DataFrame(columns))


def scores(scored: pl.DataFrame) -> pl.DataFrame:
    """One forecaster's scores over all its forecasts and by each split."""
    frame = scored.with_columns(
        pl.lit("all").alias("all"), pl.col("session").dt.year().alias("year")
    )
    losses = ["pinball", *(f"score_{percent}" for percent in _PERCENTS)]
    parts = []
    for split in ("all", "year", *GROUPS):
        keys = pl.col(split).cast(pl.String).alias("part")
        by_session = frame.group_by(keys, "session").agg(pl.col(losses).mean())
        parts.append(
            by_session.group_by("part")
            .agg(pl.len().alias("sessions"), pl.col(losses).mean())
            .join(
                frame.group_by(keys).agg(
                    pl.len().alias("forecasts"),
                    *(pl.col(f"width_{percent}").mean() for percent in _PERCENTS),
                    *(
                        pl.col(f"covered_{percent}").mean().alias(f"coverage_{percent}")
                        for percent in _PERCENTS
                    ),
                ),
                on="part",
            )
            .with_columns(pl.lit(split).alias("split"))
            .sort("part")
        )
    return pl.concat(parts)


def _pairs(forecasters: Sequence[str]) -> Iterator[tuple[str, str]]:
    """Each forecaster against LightGBM on the features, and the autoencoder's also against
    principal components and against the volatility baseline."""
    for name in forecasters:
        if name != FEATURES.name:
            yield name, FEATURES.name
    for other in (PCA.name, VOLATILITY.name):
        if {AUTOENCODER.name, other} <= set(forecasters):
            yield AUTOENCODER.name, other


def comparisons(losses: dict[str, dict[str, np.ndarray]], horizon: int) -> pl.DataFrame:
    """The comparisons of forecasters by their mean loss a session, `losses[loss][forecaster]`,
    for outcomes that span `horizon` sessions."""
    rows = []
    for loss, by_forecaster in losses.items():
        for name, against in _pairs(list(by_forecaster)):
            own, other = by_forecaster[name], by_forecaster[against]
            statistic, p_value = diebold_mariano(own, other, horizon)
            difference = float(np.mean(own - other))
            rows.append(
                {
                    "test": "diebold_mariano",
                    "loss": loss,
                    "forecaster": name,
                    "against": against,
                    "sessions": len(own),
                    "difference": difference,
                    "relative": difference / float(np.mean(other)),
                    "statistic": statistic,
                    "p_value": p_value,
                }
            )
        # The other seeds repeat the autoencoder, so they are no rivals of their own.
        rivals = {
            name: series
            for name, series in by_forecaster.items()
            if FORECASTERS[name].follows is None
        }
        rows.extend(
            {
                "test": "confidence_set",
                "loss": loss,
                "forecaster": name,
                "sessions": len(rivals[name]),
                "p_value": p_value,
            }
            for name, p_value in model_confidence_set(rivals).items()
        )
    columns = {name: kind for name, kind in FORECAST_TESTS_SCHEMA.items() if name != "task"}
    return pl.DataFrame(rows, schema=columns)


def coverage_tests(scored: pl.DataFrame, horizon: int) -> pl.DataFrame:
    """One forecaster's coverage, tested over all its forecasts and in each Calibration group."""
    groups = [
        (dict.fromkeys(GROUPS), scored),
        *(
            (dict(zip(GROUPS, key, strict=True)), group)
            for key, group in sorted(scored.partition_by(GROUPS, as_dict=True).items())
        ),
    ]
    rows = []
    for group, forecasts in groups:
        sessions = forecasts.get_column("ordinal").to_numpy()
        for coverage, percent in zip(RANGES, _PERCENTS, strict=True):
            covered = forecasts.get_column(f"covered_{percent}").to_numpy()
            result = session_coverage_test(covered, sessions, coverage, horizon)
            rows.append(
                {
                    "nominal": coverage,
                    **group,
                    "forecasts": result.forecasts,
                    "sessions": len(np.unique(sessions)),
                    "coverage": result.coverage,
                    "coverage_p": result.coverage_p,
                    "independence_p": result.independence_p,
                    "conditional_p": result.conditional_p,
                }
            )
    columns = {
        name: kind
        for name, kind in COVERAGE_TESTS_SCHEMA.items()
        if name not in ("task", "forecaster")
    }
    return pl.DataFrame(rows, schema=columns)


def _scored(context: Context, span: Span) -> Iterator[tuple[str, pl.DataFrame]]:
    """Each forecaster's scored forecasts in order of session, on the same rows as the others'."""
    require_frozen()
    if span.name != WALK_FORWARD_SPAN:
        require_opened()
    first: pl.DataFrame | None = None
    for forecaster in span.forecasters:
        forecasts = context.tables.read("forecasts", span.runs(forecaster))
        rows = forecasts.select("event_id", "cik", "role", "outcome")
        first = rows if first is None else first
        if not rows.equals(first):
            raise RuntimeError(f"{forecaster.name} forecast other rows of {span.partition}")
        if forecasts.height:
            yield forecaster.name, with_losses(forecasts)


def _labelled(frame: pl.DataFrame, schema: dict[str, pl.DataType], **labels: str) -> pl.DataFrame:
    return (
        frame.with_columns(pl.lit(value).alias(name) for name, value in labels.items())
        .select(schema.keys())
        .cast(pl.Schema(schema))
    )


def _forecast_scores(context: Context, partition: str) -> pl.DataFrame:
    span = Span.of(partition)
    parts = [
        _labelled(scores(scored), FORECAST_SCORES_SCHEMA, task=span.task.name, forecaster=name)
        for name, scored in _scored(context, span)
    ]
    return pl.concat(parts) if parts else pl.DataFrame(schema=FORECAST_SCORES_SCHEMA)


def _forecast_tests(context: Context, partition: str) -> pl.DataFrame:
    span = Span.of(partition)
    losses: dict[str, dict[str, np.ndarray]] = {loss: {} for loss in TESTED_LOSSES}
    for name, scored in _scored(context, span):
        sessions = scored.get_column("ordinal").to_numpy()
        for loss in TESTED_LOSSES:
            _, losses[loss][name] = session_means(sessions, scored.get_column(loss).to_numpy())
    if not losses[TESTED_LOSSES[0]]:
        return pl.DataFrame(schema=FORECAST_TESTS_SCHEMA)
    compared = comparisons(losses, span.task.horizon)
    return _labelled(compared, FORECAST_TESTS_SCHEMA, task=span.task.name)


def _coverage_tests(context: Context, partition: str) -> pl.DataFrame:
    span = Span.of(partition)
    parts = [
        _labelled(
            coverage_tests(scored, span.task.horizon),
            COVERAGE_TESTS_SCHEMA,
            task=span.task.name,
            forecaster=name,
        )
        for name, scored in _scored(context, span)
    ]
    return pl.concat(parts) if parts else pl.DataFrame(schema=COVERAGE_TESTS_SCHEMA)


def _partitions(context: Context) -> list[str]:
    names = (WALK_FORWARD_SPAN, HOLDOUT.name) if is_opened() else (WALK_FORWARD_SPAN,)
    return [
        Span(context.settings.corpus, task, name, suite).partition
        for name in names
        for suite in SUITES
        for task in TASKS
    ]


def _reads(_: Context, partition: str) -> dict[str, Read]:
    span = Span.of(partition)
    return {"forecasts": [run for one in span.forecasters for run in span.runs(one)]}


FORECAST_SCORES = Step(
    name="forecast_scores",
    version="1",
    compute=_forecast_scores,
    partitions=_partitions,
    inputs=("forecasts",),
    reads=_reads,
    checks=(
        checks.schema(FORECAST_SCORES_SCHEMA),
        checks.not_null(*FORECAST_SCORES_SCHEMA),
        checks.unique("forecaster", "split", "part"),
        *(checks.in_range(f"width_{percent}", 0.0) for percent in _PERCENTS),
    ),
)

FORECAST_TESTS = Step(
    name="forecast_tests",
    version="1",
    compute=_forecast_tests,
    partitions=_partitions,
    inputs=("forecasts",),
    reads=_reads,
    checks=(
        checks.schema(FORECAST_TESTS_SCHEMA),
        checks.not_null("task", "test", "loss", "forecaster", "sessions", "p_value"),
    ),
)

COVERAGE_TESTS = Step(
    name="coverage_tests",
    version="1",
    compute=_coverage_tests,
    partitions=_partitions,
    inputs=("forecasts",),
    reads=_reads,
    checks=(
        checks.schema(COVERAGE_TESTS_SCHEMA),
        checks.not_null("task", "forecaster", "nominal", "coverage", "coverage_p"),
    ),
)

STEPS = (FORECAST_SCORES, FORECAST_TESTS, COVERAGE_TESTS)
