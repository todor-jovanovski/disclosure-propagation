from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.baseline_ranges import HALF_LIFE, volatility
from disprop.portfolio import (
    MIN_CALIBRATION_WINDOWS,
    portfolio_ranges,
    portfolio_series,
)

START = date(2020, 1, 1)
NO_EVENTS = pl.DataFrame(schema={"cik": pl.Int64, "day0": pl.Date, "window_end": pl.Date})


def returns(columns: dict[int, list[float | None]]) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"cik": cik, "session": START + timedelta(days=index), "ret": value}
            for cik, values in columns.items()
            for index, value in enumerate(values)
        ],
        schema={"cik": pl.Int64, "session": pl.Date, "ret": pl.Float64},
    )


def test_the_series_weights_returns_and_needs_every_holding() -> None:
    series = portfolio_series(
        returns({1: [0.01, 0.02, None], 2: [0.03, -0.02, 0.01]}), NO_EVENTS, {1: 0.25, 2: 0.75}
    )

    assert series.get_column("ret").to_list() == pytest.approx([0.025, -0.01, None])
    assert not series.get_column("event_day").any()


def test_windows_count_as_events_from_a_tenth_of_the_value() -> None:
    days = [START, START + timedelta(days=1)]
    events = pl.DataFrame(
        {"cik": [1, 2], "day0": days, "window_end": days},
        schema={"cik": pl.Int64, "day0": pl.Date, "window_end": pl.Date},
    )
    frame = returns({1: [0.0, 0.0], 2: [0.0, 0.0], 3: [0.0, 0.0]})

    series = portfolio_series(frame, events, {1: 0.05, 2: 0.10, 3: 0.85})

    assert series.get_column("event_day").to_list() == [False, True]


def test_the_volatility_is_the_holdings_weighted_covariance() -> None:
    generator = np.random.default_rng(0)
    size = 300
    common = generator.normal(0, 0.01, size)
    first = common + generator.normal(0, 0.01, size)
    second = common + generator.normal(0, 0.02, size)
    weights = np.array([0.6, 0.4])
    series = portfolio_series(
        returns({1: first.tolist(), 2: second.tolist()}), NO_EVENTS, {1: 0.6, 2: 0.4}
    )

    decay = 0.5 ** (1 / HALF_LIFE)
    factors = decay ** np.arange(size)[::-1]
    stacked = np.stack([first, second])
    covariance = (stacked * factors) @ stacked.T / factors.sum()
    expected = float(np.sqrt(weights @ covariance @ weights))

    sigma = volatility(series.with_columns(pl.lit(0).alias("cik")), HALF_LIFE)
    assert sigma.get_column("sigma")[-1] == pytest.approx(expected)


def test_ranges_are_calibrated_on_the_portfolios_own_past_year() -> None:
    generator = np.random.default_rng(1)
    days = 600
    series = pl.DataFrame(
        {
            "session": [START + timedelta(days=index) for index in range(days)],
            "ret": generator.normal(0, 0.01, days),
            "event_day": [False] * days,
        }
    )
    last = START + timedelta(days=days - 1)

    result = portfolio_ranges(series, last)

    assert result.withheld is None
    by_key = {(item.horizon, item.coverage): item for item in result.ranges}
    one_day = by_key[(1, 0.80)]
    assert one_day.calibration_windows >= 300
    assert one_day.half_width == pytest.approx(0.0128, rel=0.25)
    assert by_key[(1, 0.95)].half_width > one_day.half_width
    assert by_key[(5, 0.80)].half_width > one_day.half_width


def test_ranges_are_withheld_without_enough_windows_free_of_events() -> None:
    generator = np.random.default_rng(2)
    days = 600
    series = pl.DataFrame(
        {
            "session": [START + timedelta(days=index) for index in range(days)],
            "ret": generator.normal(0, 0.01, days),
            "event_day": [index % 3 != 0 for index in range(days)],
        }
    )

    result = portfolio_ranges(series, START + timedelta(days=days - 1))

    assert result.ranges == []
    assert result.withheld is not None
    assert f"{MIN_CALIBRATION_WINDOWS} needed" in result.withheld


def test_ranges_are_withheld_without_a_volatility() -> None:
    series = pl.DataFrame(
        {"session": [START], "ret": [0.01], "event_day": [False]},
    )

    assert portfolio_ranges(series, START).withheld == (
        "not enough shared price history for a volatility"
    )
