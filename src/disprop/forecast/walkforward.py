"""Walk-forward evaluation (spec 11.3, 12, 13).

Each year from 2020 is forecast by models trained only on earlier Events, in expanding windows of
at least three years, and the Final holdout the same way once it is opened. A fold's training
period splits in time: the model is fitted on its start, its settings chosen from a fixed budget of
trials by pinball loss on the last year fitted, and its last 12 months are held out to calibrate
the ranges, so calibration scores are out of sample. Between fitting, calibration and test, 20
sessions are left out, which outcome windows reaching into the next period would otherwise span.

A model forecasts each outcome in units of the firm's own volatility before the Event, measured
as its typical move: its mean absolute abnormal return of a day, recent days weighing more, which
one jump moves less and for a shorter time than it does a standard deviation. Outcomes spread in
proportion to it, which trees can only approximate in steps, so in returns LightGBM would spend its
rounds on relearning the volatility baseline; in these units it starts from it. Its ranges widen in
the same units, by more for a volatile firm than for a calm one, and every loss is measured in
returns.

A forecaster's representation is fitted with its model and on the same rows, so an autoencoder is
pretrained anew for each fold, on feature rows from before its calibration year, and then frozen.

Through the test period the ranges adapt online per Calibration group (VIX tercile, Event class,
size tercile and role), learning from each forecast only once its outcome has resolved, as a live
system would. VIX terciles are those of the sessions the fold's model was fitted on.
"""

import logging
import time
from collections.abc import Hashable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

import numpy as np
import polars as pl

from disprop.forecast.conformal import (
    MondrianCalibration,
    adaptive_widening,
    conformity_scores,
    rearrange,
)
from disprop.forecast.evaluation import pinball_loss, session_means
from disprop.forecast.forecasters import Forecaster, Trial
from disprop.forecast.models import LEVELS, QuantileModel
from disprop.forecast.representations import Representation
from disprop.forecast.rows import ForecastRows
from disprop.preregistration import FINAL_HOLDOUT_START

log = logging.getLogger(__name__)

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
GROUPS = ("vix_tercile", "event_class", "size_group", "role")


@dataclass(frozen=True)
class Period:
    """A span of sessions forecast by one fold, open-ended for the last."""

    name: str
    start: date
    end: date | None = None


HOLDOUT = Period("holdout", FINAL_HOLDOUT_START)
# The rows end with their sample's last Event (`rows.Sample`), so neither the Final holdout nor the
# last year, whose rows leave the holdout's Events out, needs an end.
WALK_FORWARD: tuple[Period, ...] = tuple(
    Period(str(year), date(year, 1, 1), date(year + 1, 1, 1) if year < HOLDOUT.start.year else None)
    for year in range(FIRST_TEST_YEAR, HOLDOUT.start.year + 1)
)


@dataclass(frozen=True)
class Fold:
    """The rows of one test period and of what trains for it, each a run of consecutive rows."""

    tune_fit: slice
    tune: slice
    fit: slice
    calibration: slice
    test: slice


def _years_before(day: date, years: int) -> date:
    return date(day.year - years, day.month, day.day)


def fold_of(
    period: Period, sessions: Sequence[date], ordinal: np.ndarray, embargo: int = EMBARGO_SESSIONS
) -> Fold | None:
    """A test period's fold over rows in order of these sessions and their ordinals, or None
    without three years before it or any row in it.

    Calibration holds the 12 months before the period, fitting everything before those, and tuning
    the last 12 months fitted; each stops `embargo` sessions before the next one starts.
    """
    days = np.asarray(sessions, dtype="datetime64[D]")

    def first(day: date) -> int:
        return int(np.searchsorted(days, np.datetime64(day)))

    def ending(start: int) -> int:
        """Where rows at least the embargo before the session of row `start` end."""
        return int(np.searchsorted(ordinal, ordinal[start] - embargo))

    test = slice(first(period.start), len(days) if period.end is None else first(period.end))
    if test.start == test.stop or period.start.year - days[0].astype(object).year < (
        MIN_TRAINING_YEARS
    ):
        return None
    calibration = first(_years_before(period.start, 1))
    tune = first(_years_before(period.start, 2))
    return Fold(
        tune_fit=slice(0, ending(tune)),
        tune=slice(tune, ending(calibration)),
        fit=slice(0, ending(calibration)),
        calibration=slice(calibration, ending(test.start)),
        test=test,
    )


@dataclass(frozen=True)
class TrialResult:
    trial: Trial
    # The mean over the tuning year's sessions of their mean pinball loss.
    loss: float
    # What the model settled on the tuning year, as parameters of the final fit.
    settled: Mapping[str, Any]
    # How many columns the model read: the features, or a compression's values.
    columns: int
    # The share of the tuning year's feature variance the representation keeps, by feature group.
    variance_kept: Mapping[str, float]


def tune(
    forecaster: Forecaster, rows: ForecastRows, fold: Fold, levels: Sequence[float] = LEVELS
) -> list[TrialResult]:
    """Every trial of the forecaster's budget: fitted before the tuning year and scored on it.

    Trials with the same representation settings share one fitted representation.
    """
    read = forecaster.reading.of(rows)
    features, outcomes = read.values, rows.outcomes
    units = units_of_return(rows.volatility, fold.tune_fit)
    scaled = outcomes / units
    sessions = rows.frame.get_column("ordinal").to_numpy()[fold.tune]
    results: dict[int, TrialResult] = {}
    for settings in _distinct([trial.representation for trial in forecaster.trials]):
        started = time.monotonic()
        representation = forecaster.represent(settings).fit(features[fold.tune_fit])
        learnt = representation.transform(features[fold.tune_fit])
        held = representation.transform(features[fold.tune])
        kept = representation.variance_kept(features[fold.tune], read.groups)
        log.info("%s %s read in %.0fs", forecaster.name, settings, time.monotonic() - started)
        for number, trial in enumerate(forecaster.trials):
            if trial.representation != settings:
                continue
            started = time.monotonic()
            model = forecaster.model(**trial.model, levels=levels)
            settled = model.settle(learnt, scaled[fold.tune_fit], held, scaled[fold.tune])
            quantiles = rearrange(model.predict(held)) * units[fold.tune, None]
            losses = pinball_loss(outcomes[fold.tune], quantiles, levels)
            loss = float(session_means(sessions, losses)[1].mean())
            results[number] = TrialResult(trial, loss, settled, learnt.shape[1], kept)
            elapsed = time.monotonic() - started
            log.info("%s trial %d: %.6f in %.0fs", forecaster.name, number, loss, elapsed)
    return [results[number] for number in range(len(forecaster.trials))]


def _distinct(settings: Sequence[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [one for position, one in enumerate(settings) if one not in settings[:position]]


def best(results: Sequence[TrialResult]) -> int:
    """The number of the trial with the lowest loss, the first of equals."""
    return int(np.argmin([result.loss for result in results]))


def units_of_return(volatility: np.ndarray, fitted: slice) -> np.ndarray:
    """Each row's unit: its firm's volatility, or the fitted rows' median where it is unknown."""
    known = volatility > 0
    return np.where(known, volatility, np.median(volatility[fitted][known[fitted]]))


def vix_terciles(vix: np.ndarray, ordinal: np.ndarray, fitted: slice) -> np.ndarray:
    """Each row's VIX tercile, 1 calmest to 3, by the breakpoints of the fitted rows' sessions."""
    _, firsts = np.unique(ordinal[fitted], return_index=True)
    breakpoints = np.quantile(vix[fitted][firsts], [1 / 3, 2 / 3])
    return np.searchsorted(breakpoints, vix) + 1


def fitted(
    forecaster: Forecaster,
    trial: Trial,
    settled: Mapping[str, Any],
    features: np.ndarray,
    rows: ForecastRows,
    fold: Fold,
    levels: Sequence[float] = LEVELS,
) -> tuple[Representation, QuantileModel]:
    """The forecaster fitted on the fold's fitting rows, of which it reads these `features`: its
    representation and its model, which forecasts in units of the firm's volatility."""
    representation = forecaster.represent(trial.representation).fit(features[fold.fit])
    outcomes = rows.outcomes / units_of_return(rows.volatility, fold.fit)
    model = forecaster.model(**{**trial.model, **settled}, levels=levels).fit(
        representation.transform(features[fold.fit]), outcomes[fold.fit]
    )
    return representation, model


def forecast(
    forecaster: Forecaster,
    trial: Trial,
    settled: Mapping[str, Any],
    rows: ForecastRows,
    fold: Fold,
    levels: Sequence[float] = LEVELS,
    ranges: Mapping[float, tuple[float, float]] = RANGES,
) -> pl.DataFrame:
    """The test period's forecasts with calibrated, adaptive ranges: each row with its Calibration
    group, its quantiles as `q05` to `q95` and its ranges as `lower_80` and `upper_80`."""
    features, frame = forecaster.reading.of(rows).values, rows.frame
    units = units_of_return(rows.volatility, fold.fit)
    outcomes = rows.outcomes / units
    representation, model = fitted(forecaster, trial, settled, features, rows, fold, levels)

    def quantiles(part: slice) -> np.ndarray:
        return rearrange(model.predict(representation.transform(features[part])))

    calibrating, tested = quantiles(fold.calibration), quantiles(fold.test)
    ordinal = frame.get_column("ordinal").to_numpy()
    resolved = frame.get_column("resolved").to_numpy()
    terciles = vix_terciles(frame.get_column("vix").to_numpy(), ordinal, fold.fit)
    grouped = frame.with_columns(pl.Series("vix_tercile", terciles, dtype=pl.Int8))
    keys: list[Hashable] = [tuple(row) for row in grouped.select(GROUPS).iter_rows()]
    place = {level: position for position, level in enumerate(levels)}
    columns = {
        f"q{round(level * 100):02d}": tested[:, position] for level, position in place.items()
    }
    for coverage, (low, high) in ranges.items():
        lower, upper = tested[:, place[low]], tested[:, place[high]]
        calibration = MondrianCalibration.fit(
            conformity_scores(
                outcomes[fold.calibration], calibrating[:, place[low]], calibrating[:, place[high]]
            ),
            keys[fold.calibration],
        )
        widening = adaptive_widening(
            conformity_scores(outcomes[fold.test], lower, upper),
            keys[fold.test],
            ordinal[fold.test],
            resolved[fold.test],
            calibration,
            1 - coverage,
        )
        name = round(coverage * 100)
        # A range narrowed past its middle closes there.
        middle = (lower + upper) / 2
        columns[f"lower_{name}"] = np.minimum(lower - widening, middle)
        columns[f"upper_{name}"] = np.maximum(upper + widening, middle)
    returns = {name: values * units[fold.test] for name, values in columns.items()}
    return grouped[fold.test].hstack(pl.DataFrame(returns))
