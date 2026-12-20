"""Walk-forward evaluation (spec 11.3, 12, 13).

Each year from 2020 is forecast by models trained only on earlier Events, in expanding windows of
at least three years. A fold's training period splits in time: the model is fitted on its start,
its hyperparameters chosen from a fixed budget of candidates by pinball loss on the last year
fitted, and its last 12 months are held out to calibrate the ranges, so calibration scores are out
of sample. Between fitting, calibration and test, 20 sessions are left out, which outcome windows
reaching into the next period would otherwise span.

Through the test year the ranges adapt online per Calibration group, learning from each forecast
only once its outcome has resolved, as a live system would.
"""

from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import polars as pl

from disprop.forecast.conformal import (
    AdaptiveLevel,
    MondrianCalibration,
    conformity_scores,
    correction,
    rearrange,
)
from disprop.forecast.evaluation import pinball_loss
from disprop.forecast.models import LEVELS, QuantileModel

FIRST_TEST_YEAR = 2020
MIN_TRAINING_YEARS = 3
EMBARGO_SESSIONS = 20
# Each nominal coverage with the base range it conformalizes: the quantile levels of its ends.
RANGES: dict[float, tuple[float, float]] = {
    0.5: (0.25, 0.75),
    0.8: (0.1, 0.9),
    0.9: (0.05, 0.95),
    0.95: (0.05, 0.95),
}


@dataclass(frozen=True)
class Fold:
    test_year: int
    fit: np.ndarray
    tune_fit: np.ndarray
    tune: np.ndarray
    calibration: np.ndarray
    test: np.ndarray


def folds(
    day0: Sequence[date],
    ordinal: np.ndarray,
    first_test_year: int = FIRST_TEST_YEAR,
    embargo: int = EMBARGO_SESSIONS,
) -> list[Fold]:
    """The folds over rows with these Day 0s and session ordinals, as boolean masks.

    For test year Y, calibration holds year Y-1, fitting the years before it, tuning the last of
    those; each set stops `embargo` sessions before the next one starts.
    """
    years = np.array([day.year for day in day0])
    first_year = int(years.min())
    result = []
    for test_year in range(first_test_year, int(years.max()) + 1):
        if test_year - first_year < MIN_TRAINING_YEARS:
            continue
        test = years == test_year
        calibration_year = years == test_year - 1
        tune_year = years == test_year - 2
        test_start = ordinal[test].min()
        calibration_start = ordinal[calibration_year].min()
        tune_start = ordinal[tune_year].min()
        calibration = calibration_year & (ordinal < test_start - embargo)
        fit = (years < test_year - 1) & (ordinal < calibration_start - embargo)
        tune = tune_year & (ordinal < calibration_start - embargo)
        tune_fit = (years < test_year - 2) & (ordinal < tune_start - embargo)
        result.append(Fold(test_year, fit, tune_fit, tune, calibration, test))
    return result


def choose(
    make: Callable[[Mapping[str, Any]], QuantileModel],
    candidates: Sequence[Mapping[str, Any]],
    features: np.ndarray,
    outcomes: np.ndarray,
    fold: Fold,
    levels: Sequence[float],
) -> Mapping[str, Any]:
    """The candidate with the lowest pinball loss on the fold's tuning year."""
    losses = []
    for candidate in candidates:
        model = make(candidate).fit(features[fold.tune_fit], outcomes[fold.tune_fit])
        predicted = rearrange(model.predict(features[fold.tune]))
        losses.append(pinball_loss(outcomes[fold.tune], predicted, levels).mean())
    return candidates[int(np.argmin(losses))]


def walk_forward(
    frame: pl.DataFrame,
    features: Sequence[str],
    outcome: str,
    groups: Sequence[str],
    make: Callable[[Mapping[str, Any]], QuantileModel],
    candidates: Sequence[Mapping[str, Any]],
    levels: Sequence[float] = LEVELS,
    ranges: Mapping[float, tuple[float, float]] = RANGES,
) -> pl.DataFrame:
    """Out-of-sample forecasts of every test row with calibrated, adaptive ranges.

    `frame` holds one row per forecast with its `day0`, the session `ordinal` of its forecast
    moment, the `resolved` ordinal when its outcome is known, the Calibration group columns, the
    feature columns and the outcome.
    """
    ordered = frame.sort("ordinal", maintain_order=True)
    x = ordered.select(features).to_numpy().astype(float)
    y = ordered.get_column(outcome).to_numpy().astype(float)
    ordinal = ordered.get_column("ordinal").to_numpy()
    resolved = ordered.get_column("resolved").to_numpy()
    keys: list[Hashable] = [tuple(row) for row in ordered.select(groups).iter_rows()]
    level_index = {level: index for index, level in enumerate(levels)}
    output = []
    for fold in folds(ordered.get_column("day0").to_list(), ordinal):
        chosen = choose(make, candidates, x, y, fold, levels)
        model = make(chosen).fit(x[fold.fit], y[fold.fit])
        calibration_rows = np.flatnonzero(fold.calibration)
        calibration_quantiles = rearrange(model.predict(x[calibration_rows]))
        test_rows = np.flatnonzero(fold.test)
        test_quantiles = rearrange(model.predict(x[test_rows]))
        columns: dict[str, Any] = {
            "row": test_rows,
            "test_year": fold.test_year,
            **{
                f"q{round(level * 100):02d}": test_quantiles[:, i] for i, level in enumerate(levels)
            },
        }
        for coverage, (low, high) in ranges.items():
            lower = calibration_quantiles[:, level_index[low]]
            upper = calibration_quantiles[:, level_index[high]]
            scores = conformity_scores(y[calibration_rows], lower, upper)
            calibration = MondrianCalibration.fit(scores, [keys[i] for i in calibration_rows])
            adaptive: dict[Hashable, AdaptiveLevel] = {}
            pending: list[tuple[int, Hashable, float]] = []
            widen = np.empty(len(test_rows))
            test_lower = test_quantiles[:, level_index[low]]
            test_upper = test_quantiles[:, level_index[high]]
            for position, row in enumerate(test_rows):
                # Learn from the forecasts resolved before this one is made.
                still = []
                for when, group, score in pending:
                    if when < ordinal[row]:
                        adaptive[group].update(score, calibration.of(group))
                    else:
                        still.append((when, group, score))
                pending = still
                group = keys[row]
                level = adaptive.setdefault(group, AdaptiveLevel(1 - coverage))
                widen[position] = correction(calibration.of(group), level.current())
                score = max(test_lower[position] - y[row], y[row] - test_upper[position])
                pending.append((int(resolved[row]), group, float(score)))
            name = f"{round(coverage * 100)}"
            columns[f"lower_{name}"] = test_lower - widen
            columns[f"upper_{name}"] = test_upper + widen
        output.append(pl.DataFrame(columns))
    if not output:
        return pl.DataFrame()
    forecasts = pl.concat(output)
    return ordered.with_row_index("row").join(
        forecasts.with_columns(pl.col("row").cast(pl.UInt32)), on="row"
    )
