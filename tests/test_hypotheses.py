"""The Explanatory track end to end on the synthetic store, whose truth is known: a Supplier's and
a Customer's Transfer follows the Source's demand, a Competitor's goes against it, and a control
firm's knows nothing of it."""

import re
from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop import preregistration
from disprop.drift_portfolios import (
    alpha,
    effective_spreads,
    portfolio_returns,
    positions,
    with_final_returns,
)
from disprop.forecast.content import EVENT_CONTENT_SCHEMA
from disprop.hypotheses import (
    MAIN,
    PANEL_SCHEMA,
    TESTS_SCHEMA,
    acquisitions,
    propagation_tests,
    shock_table,
)
from disprop.hypotheses_report import explanatory_report
from disprop.intensities import MAGNITUDE_WEIGHTS
from disprop.pipeline import Runner
from disprop.preregistration import NotFrozenError
from disprop.sign_matrix import ROLES, SIGN_MATRIX, TERMS, UNPREDICTED
from tests.forecast_store import CORPUS

PARTITION = f"{CORPUS}-main"


@pytest.fixture(scope="module")
def tested(own_forecast_runner: Runner) -> Iterator[Runner]:
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            preregistration, "_has_tag", lambda repository, tag: tag == preregistration.TAG
        )
        for step in ("explanatory_panel", "source_panel", "hypothesis_tests", "drift_portfolios"):
            own_forecast_runner.run(step, [PARTITION])
        yield own_forecast_runner


def _tests(runner: Runner, **keys: str) -> pl.DataFrame:
    return runner.context.tables.read("hypothesis_tests", [PARTITION]).filter(**keys)


def test_the_sign_matrix_is_the_preregistered_one() -> None:
    root = Path(__file__).parents[1]
    for document in ("docs/preregistration.md", "docs/spec.md"):
        text = (root / document).read_text()
        rows = re.findall(r"^\| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \| ([^|]+) \|", text, re.M)
        stated = {
            f"{channel}, {scope}": tuple(
                cell.split(",")[0].replace("\u2212", "-") for cell in (supplier, customer, rival)
            )
            for channel, scope, supplier, customer, rival in rows
            if scope in ("Firm-specific", "Market-wide", "Any", "n/a")
        }
        assert stated == {row.title: row.predictions for row in SIGN_MATRIX}
    # Demand falling hurts the Supplier, so its return rises with the intensity of demand.
    demand = SIGN_MATRIX[0]
    assert [demand.predicted(role) for role in ROLES] == [1, 0, -1]
    assert set(UNPREDICTED) == {
        *(name for name in UNPREDICTED if name.endswith("economy_wide")),
        "corporate_control_acquirer",
        "corporate_control_divestiture",
        "corporate_control_spin_off",
    }


def test_the_panel_holds_each_firm_once_with_its_roles_and_controls(tested: Runner) -> None:
    panel = tested.context.tables.read("explanatory_panel", [PARTITION])
    assert panel.select("event_id", "cik").is_unique().all()
    both = panel.filter(pl.col("customer") & pl.col("competitor"))
    assert both.height > 0
    controls = panel.filter(~pl.any_horizontal(ROLES))
    assert controls.height > 0 and controls.get_column("qualified").all()
    # A Supplier's Dependency is the share its report states, in percent.
    suppliers = panel.filter(pl.col("supplier"), pl.col("day0") > date(2018, 1, 1))
    assert (suppliers["supplier_dependency"] == 10.0 + suppliers["cik"]).all()


def test_the_planted_effects_are_found_and_absent_ones_are_not(tested: Runner) -> None:
    cells = _tests(tested, run="main", term="demand_firm_specific", outcome="transfer")
    found = {row["role"]: row for row in cells.iter_rows(named=True)}
    # 1.2% for each statement, a moderate one weighing 2 and a major one 3.
    assert found["supplier"]["verdict"] == "supported"
    assert found["supplier"]["estimate"] == pytest.approx(0.0045, abs=0.0015)
    assert found["competitor"]["verdict"] == "supported" and found["competitor"]["estimate"] < 0
    # The margin for no effect on Customers comes from their predicted cells, and none is stated.
    assert found["customer"]["hypothesis"] == "H3b no effect"
    assert found["customer"]["verdict"] == "not_estimated"
    # What no Event states is not estimated, rather than given a number from rounding.
    for term in ("aligned", "aligned x dependency", "supply x specific"):
        row = _tests(tested, run="main", role="customer", term=term, outcome="transfer")
        assert row.item(0, "verdict") == "not_estimated" and row.item(0, "p_value") is None
    assert _tests(tested, hypothesis="H2b").is_empty()
    others = _tests(tested, run="main", hypothesis="H3b").filter(
        pl.col("term") != "demand_firm_specific"
    )
    assert set(others.get_column("verdict")) == {"not_estimated"}
    content = _tests(tested, run="main", hypothesis="H3c", outcome="transfer")
    assert content.item(0, "verdict") == "supported"
    alone = _tests(tested, run="main", hypothesis="Control pairs", outcome="transfer")
    assert alone.item(0, "p_value") > 0.01
    assert _tests(tested, hypothesis="H2a").item(0, "p_value") < 1.0
    # Every run and outcome is there, and nothing of the closed holdout.
    runs = set(_tests(tested).get_column("run"))
    assert {"main", "sic4", "no_own_filing", "only_realized", "shock_signs"} <= runs
    assert _tests(tested, hypothesis="HL").is_empty()


def test_placebos_find_nothing(tested: Runner) -> None:
    partitions = [f"{CORPUS}-rewired_1", f"{CORPUS}-pseudo"]
    tested.run("placebo_tests", partitions)
    placebos = tested.context.tables.read("placebo_tests", partitions)
    joint = placebos.filter(pl.col("hypothesis") == "H3c")
    assert set(joint.get_column("run")) == {"rewired_1", "pseudo"}
    assert (joint.get_column("p_value") > 0.001).all()

    report = explanatory_report(tested.context.tables, PARTITION)
    assert "| Demand down, Firm-specific | -: " in report and "Rewired placebos" in report
    assert "Pseudo-Events" in report and "None" not in report and " nan" not in report
    lines = [line for line in report.splitlines() if line.startswith("|")]
    assert all(line.endswith("|") for line in lines)


def test_the_tests_wait_for_the_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    from disprop.steps import hypotheses as steps

    monkeypatch.setattr(preregistration, "_has_tag", lambda repository, tag: False)
    for step in (steps.EXPLANATORY_PANEL, steps.SOURCE_PANEL, steps.HYPOTHESIS_TESTS):
        with pytest.raises(NotFrozenError):
            step.compute(None, PARTITION)  # type: ignore[arg-type]
    with pytest.raises(NotFrozenError):
        steps.PLACEBO_TESTS.compute(None, f"{CORPUS}-pseudo")  # type: ignore[arg-type]


def test_an_acquisition_of_a_competitor_is_a_shock_of_its_own() -> None:
    content = pl.DataFrame(
        [{"event_id": event, "net_corporate_control_acquirer_major_novel": 1} for event in "ab"]
    )
    missing = {
        name: pl.lit(0, dtype)
        for name, dtype in EVENT_CONTENT_SCHEMA.items()
        if name not in content.columns and name.startswith("net_")
    }
    content = content.with_columns(**missing)
    party = {"name": "Rival", "role": "acquired", "key": "rival", "cik": 7}
    cards = pl.DataFrame(
        {
            "event_id": ["a", "b"],
            "accession": ["a", "b"],
            "statement": [0, 0],
            "channel": "corporate_control",
            "control_subtype": "acquirer",
            "magnitude": "major",
            "novelty": "new",
            "counterparties": [[party], [{**party, "cik": 8}]],
        }
    )
    pairs = pl.DataFrame({"event_id": ["a"], "cik": [7], "role": ["competitor"]})
    shocks = shock_table(content, acquisitions(cards, pairs, MAGNITUDE_WEIGHTS), MAIN)
    assert shocks.columns == ["event_id", *TERMS]
    rows = {row["event_id"]: row for row in shocks.iter_rows(named=True)}
    assert rows["a"]["acquires_competitor"] == 3 and rows["a"]["corporate_control_acquirer"] == 0
    assert rows["b"]["acquires_competitor"] == 0 and rows["b"]["corporate_control_acquirer"] == 3


def test_a_calendar_time_portfolio_pays_its_spread_twice() -> None:
    days = [date(2022, 1, 3) + timedelta(days=offset) for offset in range(40)]
    sessions = pl.DataFrame({"session": days})
    names = [f"s{index}" for index in range(12)]
    signals = pl.DataFrame(
        {
            "security": names,
            "window_end": [days[4]] * 12,
            "signal": [1.0] * 6 + [-2.0] * 6,
        }
    )
    held = positions(signals, sessions, 5)
    assert held.filter(security="s0").get_column("session").to_list() == days[5:10]
    returns = pl.DataFrame(
        [
            {"security": name, "session": day, "ret": 0.01 if index < 6 else -0.01}
            for index, name in enumerate(names)
            for day in days
        ]
    )
    spreads = pl.DataFrame(
        {"security": names, "month": [date(2021, 12, 1)] * 12, "spread": [0.004] * 12}
    )
    series = portfolio_returns(held, returns, spreads)
    assert series.get_column("gross").to_list() == pytest.approx([0.02] * 5)
    # Half a spread on each side when opened and when closed, nothing between.
    assert series.get_column("net").to_list() == pytest.approx([0.016, 0.02, 0.02, 0.02, 0.016])


def test_a_failed_firm_returns_its_replacement_the_session_after_its_last() -> None:
    days = [date(2024, 1, day) for day in (2, 3, 4, 5)]
    sessions = pl.DataFrame({"session": days})
    returns = pl.DataFrame({"security": ["f", "f"], "session": days[:2], "ret": [-0.1, -0.2]})
    finals = pl.DataFrame(
        {"security": ["f", "g"], "last_session": [days[1], days[3]], "final_return": [-0.55, -0.3]}
    )
    # The other's session after lies past the calendar.
    assert with_final_returns(returns, finals, sessions).rows() == [
        ("f", days[0], -0.1),
        ("f", days[1], -0.2),
        ("f", days[2], -0.55),
    ]


def test_the_spread_estimate_recovers_a_bid_ask_bounce() -> None:
    rng = np.random.default_rng(3)
    spread, rows = 0.02, []
    paths = np.cumsum(rng.normal(0, 0.0005, (250, 390))).reshape(250, 390)
    for day, path in enumerate(paths):
        traded = np.exp(3 + path + rng.choice([-0.5, 0.5], 390) * spread)
        rows.append(
            {
                "security": "s",
                "session": date(2022, 1, 1) + timedelta(days=day),
                "high": traded.max(),
                "low": traded.min(),
                "close": traded[-1],
            }
        )
    found = effective_spreads(pl.DataFrame(rows))
    assert found.get_column("spread").mean() == pytest.approx(spread, rel=0.15)


def test_newey_west_errors_match_statsmodels() -> None:
    import statsmodels.api as sm

    rng = np.random.default_rng(4)
    factors = rng.normal(size=(500, 2))
    series = (
        0.1 + factors @ np.array([0.5, -0.2]) + np.convolve(rng.normal(size=504), [1] * 5, "valid")
    )
    estimate, error = alpha(series, factors, 5)
    reference = sm.OLS(series, sm.add_constant(factors)).fit(
        cov_type="HAC", cov_kwds={"maxlags": 5}
    )
    assert (estimate, error) == pytest.approx((reference.params[0], reference.bse[0]))
    assert set(TESTS_SCHEMA) >= {"hypothesis", "verdict"}


def test_equivalence_is_tested_against_the_roles_predicted_cells() -> None:
    """Two shocks reach Customers: one moves them as predicted, the other, predicted not to, does
    not."""
    rng = np.random.default_rng(5)
    events, firms = 1500, 6
    demand, supply = rng.integers(-3, 4, events), rng.integers(-3, 4, events)
    days = [date(2018, 1, 1) + timedelta(days=int(day)) for day in rng.integers(0, 900, events)]
    rows = []
    for event in range(events):
        for firm in range(firms):
            customer = firm < 3
            moved = 0.01 * supply[event] * customer
            rows.append(
                {"event_id": f"e{event}", "source_cik": 1000 + event % 50,
                 "cik": int(rng.integers(0, 400)), "day0": days[event], "supplier": False,
                 "customer": customer, "competitor": False, "supplier_dependency": 0.0,
                 "customer_dependency": 0.0, "specific": False, "own_event": False,
                 "own_filing": False, "own_headline": None, "qualified": True,
                 "traded_day0": True, "sic3": "367", "sic4": "3674", "size_group": 2,
                 "log_market_cap": 1.0, "beta": 1.0, "amihud_60": 0.1, "same_sic3": False,
                 "correlation_partner": False, "product_peer": False,
                 "source_reaction": float(rng.normal(0, 0.03)),
                 "transfer": moved + float(rng.normal(0, 0.002)), "transfer_01": 0.0,
                 "drift_5": 0.0, "drift_20": 0.0}
            )  # fmt: skip
    panel = pl.DataFrame(rows, schema=PANEL_SCHEMA)
    terms = {term: [0.0] * events for term in TERMS}
    terms["demand_firm_specific"] = demand.astype(float).tolist()
    terms["supply_firm_specific"] = supply.astype(float).tolist()
    shocks = pl.DataFrame({"event_id": [f"e{event}" for event in range(events)], **terms})
    tests = propagation_tests(panel, shocks, MAIN)
    cells = {
        row["term"]: row
        for row in tests.filter(
            pl.col("role") == "customer", pl.col("hypothesis").str.starts_with("H3b")
        ).iter_rows(named=True)
    }
    assert cells["supply_firm_specific"]["estimate"] == pytest.approx(0.01, abs=0.001)
    no_effect = cells["demand_firm_specific"]
    assert no_effect["test"] == "equivalence" and no_effect["verdict"] == "supported"
    assert no_effect["margin"] == pytest.approx(0.001, abs=0.0002)
