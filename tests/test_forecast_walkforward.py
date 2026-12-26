"""One fold of the walk-forward evaluation on made-up rows whose truth is known."""

from datetime import date

import numpy as np
import polars as pl
import pytest

from disprop.forecast.forecasters import VOLATILITY, Trial
from disprop.forecast.rows import ForecastRows
from disprop.forecast.tasks import PRIMARY
from disprop.forecast.walkforward import Period, best, fold_of, forecast, tune

YEAR = Period("2021", date(2021, 1, 1), date(2022, 1, 1))
A_SESSION = 12


def made_up(spread_from_2020: float) -> ForecastRows:
    """Forecasts of outcomes that spread in proportion to each firm's volatility, which differs
    tenfold, and by a factor more from 2020 on."""
    rng = np.random.default_rng(1)
    days = np.arange(np.datetime64("2017-01-02"), np.datetime64("2022-01-01"))
    sessions = days[np.is_busday(days)]
    ordinal = np.repeat(np.arange(len(sessions)), A_SESSION)
    volatility = np.exp(rng.uniform(np.log(0.01), np.log(0.1), len(ordinal)))
    later = np.repeat(sessions >= np.datetime64("2020-01-01"), A_SESSION)
    outcome = volatility * rng.normal(size=len(ordinal)) * np.where(later, spread_from_2020, 1.0)
    dates = np.repeat(sessions, A_SESSION)
    frame = pl.DataFrame(
        {
            "event_id": [f"e{number}" for number in range(len(ordinal))],
            "cik": np.arange(len(ordinal)),
            "role": "supplier",
            "day0": dates,
            "session": dates,
            "ordinal": ordinal,
            "resolved": ordinal,
            "event_class": "earnings",
            "size_group": 2,
            "vix": 20.0 + (ordinal % 7),
            "outcome": outcome,
        }
    )
    features = np.column_stack([volatility, rng.normal(size=len(ordinal))]).astype(np.float32)
    names = ["target_idiosyncratic_vol_60", "noise"]
    return ForecastRows(PRIMARY, frame, names, ["target", "target"], features)


def test_ranges_hold_for_calm_and_volatile_firms_alike_after_the_spread_doubles() -> None:
    rows = made_up(spread_from_2020=2.0)
    fold = fold_of(YEAR, rows.frame["session"].to_list(), rows.frame["ordinal"].to_numpy())
    assert fold is not None
    # The model knows only the calmer years; the calibration year brings the ranges up to date.
    found = forecast(VOLATILITY, Trial(), {}, rows, fold)

    assert found.get_column("session").dt.year().unique().to_list() == [2021]
    volatility = rows.volatility[fold.test]
    calm = volatility < np.quantile(volatility, 1 / 3)
    volatile = volatility > np.quantile(volatility, 2 / 3)
    for percent in (50, 80, 95):
        covered = (
            (found["outcome"] >= found[f"lower_{percent}"])
            & (found["outcome"] <= found[f"upper_{percent}"])
        ).to_numpy()
        for firms in (calm, volatile):
            assert covered[firms].mean() == pytest.approx(percent / 100, abs=0.04)
    narrow = (found["q90"] - found["q10"]).to_numpy()
    width = (found["upper_80"] - found["lower_80"]).to_numpy()
    assert np.median(width / narrow) == pytest.approx(2.0, abs=0.15)


def test_the_forecasts_of_one_period_do_not_depend_on_what_comes_after_it() -> None:
    rows = made_up(spread_from_2020=1.0)
    ordinal = rows.frame["ordinal"].to_numpy()
    fold = fold_of(YEAR, rows.frame["session"].to_list(), ordinal)
    assert fold is not None
    june = int(np.searchsorted(rows.frame["session"].to_numpy(), np.datetime64("2021-06-01")))
    changed = rows.outcomes.copy()
    changed[june:] *= 50
    later = ForecastRows(
        rows.task,
        rows.frame.with_columns(pl.Series("outcome", changed)),
        rows.names,
        rows.groups,
        rows.features,
    )
    first, second = (forecast(VOLATILITY, Trial(), {}, each, fold) for each in (rows, later))
    before = first.get_column("session") < date(2021, 6, 1)
    assert before.sum() > 1000
    assert first.filter(before).equals(second.filter(before))
    # From the next session on, the ranges answer to the wilder outcomes.
    assert first.get_column("upper_80").to_list()[-1] < second.get_column("upper_80").to_list()[-1]


def test_a_trial_is_scored_by_the_mean_loss_of_the_tuning_years_sessions() -> None:
    rows = made_up(spread_from_2020=1.0)
    fold = fold_of(YEAR, rows.frame["session"].to_list(), rows.frame["ordinal"].to_numpy())
    assert fold is not None
    # The tuning year is 2019, the last one fitted.
    tuned = rows.frame["session"][fold.tune]
    assert tuned.dt.year().unique().to_list() == [2019]
    results = tune(VOLATILITY, rows, fold, levels=(0.1, 0.5, 0.9))
    assert len(results) == 1 and best(results) == 0
    # The pinball loss of a normal outcome's own quantiles, times the mean volatility.
    expected = (0.1755 + 0.3989 + 0.1755) / 3 * rows.volatility[fold.tune].mean()
    assert results[0].loss == pytest.approx(expected, rel=0.05)
