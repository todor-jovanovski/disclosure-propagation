from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.forecast.conformal import (
    AdaptiveLevel,
    MondrianCalibration,
    conformity_scores,
    correction,
    largest_covering_alpha,
    rearrange,
)
from disprop.forecast.evaluation import (
    coverage_test,
    diebold_mariano,
    interval_score,
    model_confidence_set,
    pinball_loss,
)
from disprop.forecast.models import BoostedQuantiles, LinearQuantiles, LocationScale
from disprop.forecast.walkforward import EMBARGO_SESSIONS, folds, walk_forward


def test_pinball_loss_and_interval_score() -> None:
    y = np.array([1.0, -1.0])
    quantiles = np.array([[0.0, 2.0], [0.0, 2.0]])
    # At 10%: 0.1 * 1 for y=1 above 0, 0.9 * 1 for y=-1 below 0; at 90% below 2: 0.1 * 1, 0.1 * 3.
    assert pinball_loss(y, quantiles, [0.1, 0.9]) == pytest.approx(
        [(0.1 + 0.1) / 2, (0.9 + 0.3) / 2]
    )
    assert interval_score(np.array([3.0]), np.array([0.0]), np.array([2.0]), 0.2) == pytest.approx(
        [2.0 + 10.0 * 1.0]
    )


def test_coverage_tests_accept_calibrated_misses_and_reject_clustered_ones() -> None:
    rng = np.random.default_rng(0)
    calibrated = rng.random(2000) > 0.2
    good = coverage_test(calibrated, 0.8)
    assert good.kupiec_p > 0.05 and good.independence_p > 0.05
    assert good.coverage == pytest.approx(0.8, abs=0.03)
    clustered = np.repeat(rng.random(200) > 0.2, 10)
    assert coverage_test(clustered, 0.8).independence_p < 1e-6
    too_few = rng.random(2000) > 0.1
    assert coverage_test(too_few, 0.8).kupiec_p < 1e-6


def test_forecast_comparisons_favour_the_lower_loss() -> None:
    rng = np.random.default_rng(1)
    better = rng.gamma(2.0, 1.0, 500)
    worse = better + 0.3 + rng.normal(0, 0.2, 500)
    statistic, p_value = diebold_mariano(better, worse, horizon=5)
    assert statistic < 0 and p_value < 1e-6
    p_values = model_confidence_set({"better": better, "worse": worse}, reps=200)
    assert p_values["better"] == 1.0 and p_values["worse"] < 0.05


def test_ranges_conformalize_by_group_and_adapt_online() -> None:
    assert rearrange(np.array([[0.2, 0.1, 0.3]])).tolist() == [[0.1, 0.2, 0.3]]
    scores = np.arange(1, 20, dtype=float)
    # The ceil(0.9 * 20) = 18th smallest of 19 scores; beyond them at a level too strict.
    assert correction(scores, 0.1) == 18.0 and correction(scores, 0.01) == np.inf
    assert largest_covering_alpha(18.5, scores) == pytest.approx(1 - 18 / 20)
    assert conformity_scores(np.array([5.0]), np.array([0.0]), np.array([2.0])).tolist() == [3.0]
    calibration = MondrianCalibration.fit(np.arange(60.0), ["big"] * 55 + ["small"] * 5)
    assert len(calibration.of("big")) == 55 and len(calibration.of("small")) == 60

    rng = np.random.default_rng(2)
    reference = np.sort(rng.normal(size=400))
    level = AdaptiveLevel(0.2)
    misses = []
    for step in range(3000):
        # From the middle on, outcomes spread twice as wide as the calibration scores.
        score = rng.normal() * (2.0 if step >= 1500 else 1.0)
        misses.append(score > correction(reference, level.current()))
        level.update(score, reference)
    assert np.mean(misses[2000:]) == pytest.approx(0.2, abs=0.04)
    assert level.current() < 0.1


def test_quantile_models_track_conditional_quantiles() -> None:
    rng = np.random.default_rng(3)
    x = rng.uniform(0, 2, size=(4000, 2))
    y = x[:, 0] + rng.normal(size=4000) * (0.5 + x[:, 1])
    for model in (
        BoostedQuantiles(levels=(0.1, 0.5, 0.9), rounds=200, params={"learning_rate": 0.05}),
        LinearQuantiles(levels=(0.1, 0.5, 0.9)),
    ):
        predicted = model.fit(x, y).predict(x)
        below = (y[:, None] < predicted).mean(axis=0)
        assert below == pytest.approx([0.1, 0.5, 0.9], abs=0.03)
    baseline = LocationScale(location=0, scale=1, levels=(0.5,)).fit(x, y).predict(x[:1])
    assert baseline.shape == (1, 1)


def synthetic_events(rng: np.random.Generator) -> pl.DataFrame:
    days = [date(2017, 1, 2) + timedelta(days=offset) for offset in range(7 * 365)]
    sessions = [day for day in days if day.weekday() < 5]
    rows = []
    for ordinal, day in enumerate(sessions):
        for _ in range(3):
            volatility = rng.uniform(0.5, 2.0)
            rows.append(
                {
                    "day0": day,
                    "ordinal": ordinal,
                    "resolved": ordinal + 1,
                    "role": "supplier" if rng.random() < 0.5 else "customer",
                    "volatility": volatility,
                    "noise": rng.normal(),
                    "outcome": rng.normal() * volatility,
                }
            )
    return pl.DataFrame(rows)


def test_folds_keep_their_periods_apart_by_the_embargo() -> None:
    frame = synthetic_events(np.random.default_rng(4))
    ordinal = frame.get_column("ordinal").to_numpy()
    found = folds(frame.get_column("day0").to_list(), ordinal)
    assert [fold.test_year for fold in found] == [2020, 2021, 2022, 2023]
    for fold in found:
        assert ordinal[fold.fit].max() + EMBARGO_SESSIONS < ordinal[fold.calibration].min()
        assert ordinal[fold.calibration].max() + EMBARGO_SESSIONS < ordinal[fold.test].min()
        assert ordinal[fold.tune_fit].max() + EMBARGO_SESSIONS < ordinal[fold.tune].min()
        assert not (fold.tune & fold.calibration).any()


def test_walk_forward_ranges_cover_out_of_sample() -> None:
    frame = synthetic_events(np.random.default_rng(5))
    forecasts = walk_forward(
        frame,
        features=["volatility", "noise"],
        outcome="outcome",
        groups=["role"],
        make=lambda params: LinearQuantiles(),
        candidates=[{}],
    )
    assert set(forecasts.get_column("test_year").unique().to_list()) == {2020, 2021, 2022, 2023}
    for coverage in (50, 80, 95):
        covered = (forecasts["outcome"] >= forecasts[f"lower_{coverage}"]) & (
            forecasts["outcome"] <= forecasts[f"upper_{coverage}"]
        )
        assert covered.mean() == pytest.approx(coverage / 100, abs=0.02)


def test_portfolio_draws_keep_each_events_common_component() -> None:
    from disprop.forecast.portfolio import impact_draws, synthetic_portfolios

    rng = np.random.default_rng(6)
    rows = []
    for event in range(300):
        common = rng.normal(0, 0.02)
        for _ in range(10):
            role = "supplier" if rng.random() < 0.5 else "customer"
            rows.append(
                {"event_id": str(event), "role": role, "residual": common + rng.normal(0, 0.01)}
            )
    residuals = pl.DataFrame(rows)
    holdings = pl.DataFrame(
        {
            "weight": [0.25] * 4,
            "median": [0.01, 0.0, 0.0, -0.01],
            "role": ["supplier", "customer"] * 2,
        }
    )

    draws = impact_draws(holdings, residuals, draws=4000, seed=1)

    # Independent residuals would give a standard deviation of about 0.0112; the Event's common
    # component keeps it near 0.02.
    assert draws.std() == pytest.approx(np.sqrt(0.02**2 + 0.01**2 / 4), rel=0.1)
    # The medians cancel, so the draws centre on the historical residuals' mean.
    assert draws.mean() == pytest.approx(residuals["residual"].mean(), abs=0.002)

    day = pl.DataFrame(
        {
            "cik": list(range(300)),
            "market_cap": rng.lognormal(22, 1, 300),
            "sector": [f"s{cik % 6}" for cik in range(300)],
        }
    )
    portfolios = synthetic_portfolios(day, seed=2, count=5)
    families = [portfolio.family for portfolio in portfolios]
    assert families.count("random") == 5 and families.count("sector") == 5
    index = next(portfolio for portfolio in portfolios if portfolio.family == "index")
    assert len(index.ciks) == 100 and index.weights.sum() == pytest.approx(1.0)
    sector = next(portfolio for portfolio in portfolios if portfolio.family == "sector")
    assert len({cik % 6 for cik in sector.ciks}) == 1
