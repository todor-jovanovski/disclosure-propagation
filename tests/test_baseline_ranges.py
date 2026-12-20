from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.baseline_ranges import (
    MIN_OBSERVATIONS,
    calibration,
    conformal_level,
    event_days,
    outcomes,
    size_groups,
    volatility,
)

START = date(2020, 1, 1)


def series(returns: list[float | None], cik: int = 1) -> pl.DataFrame:
    return pl.DataFrame(
        {
            "cik": [cik] * len(returns),
            "session": [START + timedelta(days=index) for index in range(len(returns))],
            "ret": returns,
        },
        schema={"cik": pl.Int64, "session": pl.Date, "ret": pl.Float64},
    )


def test_volatility_needs_enough_returns_and_carries_over_missing_days() -> None:
    returns: list[float | None] = [0.01, -0.01] * MIN_OBSERVATIONS
    returns[MIN_OBSERVATIONS + 5] = None
    sigma = volatility(series(returns), half_life=20).get_column("sigma")

    assert sigma[MIN_OBSERVATIONS - 2] is None
    assert sigma[MIN_OBSERVATIONS - 1] == pytest.approx(0.01)
    assert sigma[MIN_OBSERVATIONS + 5] == pytest.approx(0.01)


def test_outcomes_compound_the_horizon_and_flag_announcement_windows() -> None:
    frame = series([0.0, 0.10, 0.10, 0.0, 0.0, 0.0, 0.0])
    events = pl.DataFrame(
        {"cik": [1], "day0": [START + timedelta(days=5)], "window_end": [START + timedelta(days=6)]}
    )
    flagged = outcomes(event_days(frame, events), horizons=(1, 2))

    assert flagged.get_column("event_day").to_list() == [False] * 5 + [True, True]
    assert flagged.get_column("ret_2d")[0] == pytest.approx(0.21)
    assert flagged.get_column("event_2d").to_list()[:5] == [False, False, False, True, True]
    assert flagged.get_column("ret_2d")[5] is None


def test_size_groups_are_terciles_of_known_market_values() -> None:
    frame = pl.DataFrame(
        {
            "session": [START] * 7,
            "market_cap": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, None],
            "in_universe": True,
        }
    )
    assert size_groups(frame).get_column("size_group").to_list() == [1, 1, 2, 2, 3, 3, 0]


def test_companies_outside_the_universe_are_placed_by_its_breakpoints() -> None:
    frame = pl.DataFrame(
        {
            "session": [START] * 9,
            "market_cap": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 0.5, 3.5, 100.0],
            "in_universe": [True] * 6 + [False] * 3,
        }
    )
    groups = size_groups(frame).get_column("size_group").to_list()
    # Excluded companies neither move the Universe's terciles nor form their own.
    assert groups == [1, 1, 2, 2, 3, 3, 1, 2, 3]


def test_a_lone_universe_company_is_mid_sized() -> None:
    frame = pl.DataFrame({"session": [START], "market_cap": [7.0], "in_universe": [True]})
    assert size_groups(frame).get_column("size_group").to_list() == [2]


def test_conformal_multipliers_reach_their_coverage_on_ordinary_days() -> None:
    generator = np.random.default_rng(0)
    days = 700
    returns = generator.normal(0.0, 0.02, size=(30, days))
    frames = [series(list(row), cik=cik) for cik, row in enumerate(returns)]
    frame = pl.concat(frames).with_columns(
        pl.lit(False).alias("event_day"),
        pl.lit(1_000.0).alias("market_cap"),
        pl.lit(True).alias("in_universe"),
    )
    frame = size_groups(outcomes(volatility(frame, half_life=20)))

    multipliers = calibration(frame).filter(pl.col("calibration_count") > 1_000)
    one_day = multipliers.filter(pl.col("horizon") == 1)

    # Standard normal quantiles of 1.28 and 1.96, up to the volatility's estimation error.
    assert one_day.filter(pl.col("coverage") == 0.8).get_column("multiplier").mean() == (
        pytest.approx(1.28, abs=0.1)
    )
    assert one_day.filter(pl.col("coverage") == 0.95).get_column("multiplier").mean() == (
        pytest.approx(1.96, abs=0.15)
    )
    assert conformal_level(0.8, 9) == 8 / 9
    assert conformal_level(0.95, 9) == 1.0
