import numpy as np
import polars as pl
import pytest

from disprop.forecast.conformal import (
    AdaptiveLevel,
    MondrianCalibration,
    adaptive_widening,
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
    session_coverage_test,
    session_means,
)
from disprop.forecast.models import BoostedQuantiles, LinearQuantiles, LocationScale
from disprop.forecast.portfolio import (
    Affected,
    ErrorPool,
    impact_draws,
    synthetic_portfolios,
)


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
    assert good.coverage_p > 0.05 and good.independence_p > 0.05
    assert good.coverage == pytest.approx(0.8, abs=0.03)
    clustered = np.repeat(rng.random(200) > 0.2, 10)
    assert coverage_test(clustered, 0.8).independence_p < 1e-6
    too_few = rng.random(2000) > 0.1
    assert coverage_test(too_few, 0.8).coverage_p < 1e-6


def test_forecast_comparisons_favour_the_lower_loss() -> None:
    rng = np.random.default_rng(1)
    better = rng.gamma(2.0, 1.0, 500)
    worse = better + 0.3 + rng.normal(0, 0.2, 500)
    statistic, p_value = diebold_mariano(better, worse, horizon=5)
    assert statistic < 0 and p_value < 1e-6
    p_values = model_confidence_set({"better": better, "worse": worse}, reps=200)
    assert p_values["better"] == 1.0 and p_values["worse"] < 0.05
    # Equal forecasts are equally good, not a division by zero.
    assert diebold_mariano(better, better) == (0.0, 1.0)
    twins = model_confidence_set({"one": worse, "better": better, "two": worse}, reps=200)
    assert twins["one"] == twins["two"] < 0.05 and twins["better"] == 1.0
    assert model_confidence_set({"one": better, "two": better}) == {"one": 1.0, "two": 1.0}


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
    level = AdaptiveLevel(0.2, reference)
    misses = []
    for step in range(3000):
        # From the middle on, outcomes spread twice as wide as the calibration scores.
        score = rng.normal() * (2.0 if step >= 1500 else 1.0)
        misses.append(score > level.widening())
        level.update(score)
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


def test_a_group_learns_from_an_outcome_only_once_it_has_resolved() -> None:
    calibration = MondrianCalibration.fit(np.arange(100.0), ["group"] * 100)
    made = np.array([1, 2, 3, 4, 4])
    # Every outcome falls far outside; the first resolves only in session 3.
    scores = np.full(5, 1000.0)
    widening = adaptive_widening(
        scores, ["group"] * 5, made, np.array([3, 3, 4, 5, 5]), calibration, alpha=0.2
    )

    before = correction(calibration.of("group"), 0.2)
    assert widening[:3].tolist() == [before] * 3
    # Session 4 knows the two outcomes resolved in session 3, for both of its forecasts.
    assert widening[3] == widening[4] > before

    level = AdaptiveLevel(0.2, calibration.of("group"))
    level.update(1000.0)
    level.update(1000.0)
    assert widening[3] == level.widening()


def test_a_level_below_every_score_takes_the_largest() -> None:
    level = AdaptiveLevel(0.05, np.arange(60.0))
    for _ in range(3000):
        level.update(1000.0)
    assert correction(level.calibration, level.current()) == np.inf
    assert level.widening() == 59.0


def test_losses_are_averaged_within_each_session() -> None:
    sessions, means = session_means(np.array([2, 1, 1, 2, 2]), np.array([1.0, 2.0, 4.0, 1.0, 4.0]))
    assert sessions.tolist() == [1, 2] and means.tolist() == [3.0, 2.0]


def test_coverage_is_tested_by_session_when_its_forecasts_miss_together() -> None:
    rng = np.random.default_rng(8)
    rejected = {"by session": 0, "by forecast": 0}
    for _ in range(200):
        sessions = np.repeat(np.arange(250), 20)
        # Sessions differ in how far their outcomes spread, while 80% are covered on average.
        spread = rng.choice([0.5, 1.5], size=250)[sessions]
        covered = np.abs(spread * rng.normal(size=len(sessions))) < 1.2892
        by_session = session_coverage_test(covered, sessions, 0.8)
        rejected["by session"] += by_session.coverage_p < 0.05
        rejected["by forecast"] += coverage_test(covered, 0.8).coverage_p < 0.05
    assert rejected["by session"] / 200 < 0.12
    assert rejected["by forecast"] / 200 > 0.25


def test_session_coverage_finds_wrong_levels_and_clustered_misses() -> None:
    rng = np.random.default_rng(9)
    sessions = np.repeat(np.arange(500), 10)
    narrow = rng.random(len(sessions)) > 0.24
    assert session_coverage_test(narrow, sessions, 0.8).coverage_p < 0.001
    # Runs of 25 calm sessions, then 25 with most of the misses, 20% in all.
    turbulent = (np.arange(500) // 25) % 2 == 1
    share = np.where(turbulent, 0.35, 0.05)[sessions]
    clustered = session_coverage_test(rng.random(len(sessions)) > share, sessions, 0.8)
    assert clustered.coverage == pytest.approx(0.8, abs=0.02)
    assert clustered.independence_p < 0.001 and clustered.conditional_p < 0.001
    # Sixty single forecasts without a miss prove nothing against 95%.
    assert session_coverage_test(np.full(60, True), np.arange(60), 0.95).coverage_p > 0.05


def test_overlapping_outcomes_do_not_make_equal_forecasts_differ() -> None:
    rng = np.random.default_rng(10)
    rejected = 0
    for _ in range(300):
        # Each session's loss difference sums the shocks of the 20 sessions its outcome spans.
        difference = np.convolve(rng.normal(size=1019), np.ones(20), "valid")
        rejected += diebold_mariano(difference, np.zeros(1000), horizon=20)[1] < 0.05
    assert rejected / 300 < 0.1


def test_boosting_stops_where_the_held_out_loss_is_lowest() -> None:
    rng = np.random.default_rng(11)
    x = rng.uniform(0, 2, size=(4000, 3)).astype(np.float32)
    y = x[:, 0] * rng.normal(size=4000)
    params = {"learning_rate": 0.1, "num_leaves": 7, "min_data_in_leaf": 50}
    model = BoostedQuantiles(levels=(0.1, 0.5, 0.9), params=params, rounds=300)

    settled = model.settle(x[:3000], y[:3000], x[3000:], y[3000:])

    rounds = settled["rounds"]
    assert len(rounds) == 3 and all(1 <= count < 300 for count in rounds)
    longest = BoostedQuantiles(levels=(0.1, 0.5, 0.9), params=params, rounds=300)
    overfitted = longest.fit(x[:3000], y[:3000]).predict(x[3000:])
    levels = [0.1, 0.5, 0.9]
    assert (
        pinball_loss(y[3000:], model.predict(x[3000:]), levels).mean()
        < pinball_loss(y[3000:], overfitted, levels).mean()
    )
    again = BoostedQuantiles(levels=(0.1, 0.5, 0.9), params=params, **settled)
    refitted = again.fit(x[:3000], y[:3000]).predict(x[3000:])
    assert refitted == pytest.approx(model.predict(x[3000:]))


def test_boosting_does_not_depend_on_the_number_of_threads() -> None:
    rng = np.random.default_rng(12)
    x = rng.normal(size=(20_000, 30)).astype(np.float32)
    y = x[:, 0] + rng.normal(size=20_000)
    one, four = (
        BoostedQuantiles(levels=(0.1, 0.9), params={"num_threads": threads}, rounds=30)
        .fit(x, y)
        .predict(x)
        for threads in (1, 4)
    )
    assert np.array_equal(one, four)


def test_portfolio_draws_keep_each_groups_common_component() -> None:
    rng = np.random.default_rng(6)
    events = np.repeat(np.arange(300), 10)
    common = rng.normal(0, 1.0, 300)[events]
    errors = common + rng.normal(0, 0.5, len(events))
    # The first error of each Event is its Source's; the last Event has no Target.
    kinds = np.where(np.arange(len(events)) % 10 == 0, 0, 1)
    kinds[-10:] = 0
    pool = ErrorPool.of(events, kinds, errors)
    holdings = Affected(
        weights=np.full(4, 0.25),
        medians=np.array([0.01, 0.0, 0.0, -0.01]),
        halves=np.full(4, 0.02),
        kinds=np.array([1, 1, 1, 0]),
    )
    chosen = rng.integers(300, size=20_000)

    draws = impact_draws(holdings, pool, chosen, np.random.default_rng(1))

    # Independent errors would give a standard deviation of about 0.0112; the Event's common
    # component keeps it near 0.02.
    assert draws.std() == pytest.approx(0.02 * np.sqrt(1 + 0.25 / 4), rel=0.1)
    # The medians cancel, so the draws centre on the past errors' mean.
    assert draws.mean() == pytest.approx(0.02 * errors.mean(), abs=0.002)
    # A Source's error comes from a Source and a Target's from a Target; the last Event has none,
    # so its Targets take the next one's; and no two holdings share an error.
    own = pool.draw(np.array([0, 299, 7]), np.array([0, *[1] * 9]), np.random.default_rng(2))
    assert own[0, 0] == errors[0] and set(own[0, 1:]) == set(errors[1:10])
    assert own[1, 0] in errors[-10:] and set(own[1, 1:]) == set(errors[71:80])


def test_synthetic_portfolios_form_three_families() -> None:
    rng = np.random.default_rng(6)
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


def test_the_linear_model_agrees_with_quantile_regression() -> None:
    from statsmodels.regression.quantile_regression import QuantReg

    rng = np.random.default_rng(11)
    x = rng.normal(size=(20_000, 3))
    y = 0.5 + x @ np.array([1.0, -0.5, 0.0]) + rng.standard_t(4, 20_000) * 0.5
    design = np.column_stack([np.ones(len(x)), x])
    exact = np.column_stack(
        [design @ np.asarray(QuantReg(y, design).fit(q=level).params) for level in (0.1, 0.5)]
    )
    found = LinearQuantiles(levels=(0.1, 0.5)).fit(x, y).predict(x)
    assert np.abs(found - exact).mean() < 0.03
    # A missing value counts as its column's mean, and a heavy penalty leaves the quantile alone.
    missing = x[:2].copy()
    missing[:, 0] = np.nan
    filled = x[:2].copy()
    filled[:, 0] = x[:, 0].mean()
    model = LinearQuantiles(levels=(0.5,)).fit(x, y)
    assert model.predict(missing) == pytest.approx(model.predict(filled))
    flat = LinearQuantiles(levels=(0.5,), penalty=1e3).fit(x, y).predict(x[:50])
    assert np.ptp(flat) < 0.01 and flat[0, 0] == pytest.approx(np.median(y), abs=0.03)
