from collections import Counter
from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest
import statsmodels.api as sm

from disprop.explanatory import (
    Fit,
    benjamini_hochberg,
    equivalence_margin,
    fe_ols,
    pseudo_events,
    rewire,
    tost_p,
    wald_test,
)


def panel(rng: np.random.Generator) -> dict[str, np.ndarray]:
    # Five rows in every industry and date, so no fixed-effect group is a singleton.
    cells = np.repeat(np.arange(240), 5)
    rows = len(cells)
    dates, industries = cells // 6, cells % 6
    targets = rng.integers(0, 150, rows)
    x = rng.normal(size=(rows, 2))
    shocks = rng.normal(size=40)[dates] + rng.normal(size=150)[targets]
    cell = dates * 6 + industries
    y = 0.5 * x[:, 0] - 0.2 * x[:, 1] + rng.normal(size=240)[cell] + shocks + rng.normal(size=rows)
    return {"y": y, "x": x, "cell": cell, "date": dates, "target": targets}


def statsmodels_fit(data: dict[str, np.ndarray], groups: np.ndarray):
    cells = np.unique(data["cell"], return_inverse=True)[1]
    dummies = np.eye(cells.max() + 1)[cells]
    design = np.column_stack([data["x"], dummies])
    return sm.OLS(data["y"], design).fit(cov_type="cluster", cov_kwds={"groups": groups}), design


def test_fixed_effects_and_one_way_clusters_match_statsmodels_with_dummies() -> None:
    data = panel(np.random.default_rng(3))
    fit = fe_ols(data["y"], data["x"], ["x1", "x2"], data["cell"], [data["date"]])
    reference, design = statsmodels_fit(data, data["date"])

    assert fit.coefficients == pytest.approx(reference.params[:2], rel=1e-9)
    # fixest counts no parameter for a fixed effect nested in the clusters; statsmodels counts
    # every dummy.
    rows, nested = design.shape[0], design.shape[1] - 2
    rescale = (rows - 2) / (rows - design.shape[1])
    assert fit.covariance * rescale == pytest.approx(reference.cov_params()[:2, :2], rel=1e-8)
    assert fit.df == 39 and nested == len(np.unique(data["cell"]))


def test_two_way_clusters_add_each_dimension_and_take_away_their_intersection() -> None:
    data = panel(np.random.default_rng(4))
    fit = fe_ols(data["y"], data["x"], ["x1", "x2"], data["cell"], [data["date"], data["target"]])
    rows = len(data["y"])
    terms = []
    for groups in (data["date"], data["target"], data["date"] * 1000 + data["target"]):
        reference, design = statsmodels_fit(data, groups)
        count = len(np.unique(groups))
        scale = count / (count - 1) * (rows - 1) / (rows - design.shape[1])
        terms.append(reference.cov_params()[:2, :2] / scale)
    fewest = min(len(np.unique(data["date"])), len(np.unique(data["target"])))
    expected = fewest / (fewest - 1) * (rows - 1) / (rows - 2) * (terms[0] + terms[1] - terms[2])

    assert fit.covariance == pytest.approx(expected, rel=1e-7)


def test_false_discovery_rate_equivalence_and_joint_tests() -> None:
    assert benjamini_hochberg([0.01, 0.04, 0.03, 0.005]) == pytest.approx([0.02, 0.04, 0.04, 0.02])
    assert equivalence_margin([0.02, -0.04, 0.03]) == pytest.approx(0.003)
    fit = Fit(["a", "b"], np.array([0.0, 2.0]), np.diag([1.0, 4.0]), 10_000, 10_000)
    assert tost_p(fit, "a", 2.0) == pytest.approx(0.02275, abs=1e-4)
    statistic, p_value = wald_test(fit, ["a", "b"])
    assert statistic == pytest.approx((0 + 4.0 / 4.0) / 2)
    assert p_value == pytest.approx(0.6065, abs=1e-3)


def test_a_rewired_network_keeps_every_firms_links_by_type_and_side() -> None:
    rng = np.random.default_rng(5)
    edges = {(int(a), int(b)) for a, b in rng.integers(0, 60, size=(400, 2)) if a != b}
    supply = pl.DataFrame(
        {
            "link_id": [f"s{i}" for i in range(len(edges))],
            "link_type": "supply",
            "a_cik": [a for a, _ in edges],
            "b_cik": [b for _, b in edges],
        }
    )
    pairs = {(min(a, b), max(a, b)) for a, b in edges}
    competition = pl.DataFrame(
        {
            "link_id": [f"c{i}" for i in range(len(pairs))],
            "link_type": "competition",
            "a_cik": [a for a, _ in pairs],
            "b_cik": [b for _, b in pairs],
        }
    )
    links = pl.concat([supply, competition])

    rewired = rewire(links, seed=1)

    for kind in ("supply", "competition"):
        before = links.filter(pl.col("link_type") == kind)
        after = rewired.filter(pl.col("link_type") == kind)
        assert Counter(after["a_cik"].to_list()) == Counter(before["a_cik"].to_list())
        assert Counter(after["b_cik"].to_list()) == Counter(before["b_cik"].to_list())
        assert (after["a_cik"] != after["b_cik"]).all()
        assert after.select("a_cik", "b_cik").is_unique().all()
        changed = after.join(before, on=["a_cik", "b_cik"], how="anti").height
        assert changed > 0.5 * before.height


def test_pseudo_events_fall_in_their_year_away_from_the_sources_events() -> None:
    days = [date(2021, 1, 4) + timedelta(days=offset) for offset in range(730)]
    sessions = pl.DataFrame({"session": [day for day in days if day.weekday() < 5]})
    events = pl.DataFrame(
        {
            "event_id": ["e1", "e2"],
            "cik": [1, 1],
            "day0": [date(2021, 5, 3), date(2021, 8, 2)],
            "window_end": [date(2021, 5, 4), date(2021, 8, 2)],
        }
    )

    moved = pseudo_events(events, sessions, seed=2)

    ordinal = {day: index for index, day in enumerate(sessions["session"].to_list())}
    for row in moved.iter_rows(named=True):
        original = events.filter(pl.col("event_id") == row["event_id"]).row(0, named=True)
        assert row["day0"].year == original["day0"].year
        length = ordinal[original["window_end"]] - ordinal[original["day0"]]
        assert ordinal[row["window_end"]] - ordinal[row["day0"]] == length
        for event in events.iter_rows(named=True):
            assert abs(ordinal[row["day0"]] - ordinal[event["day0"]]) > 10
