from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.steps.abnormal import FACTORS, MIN_OBSERVATIONS, WINDOW_END, abnormal_returns

DAYS = 400
SESSIONS = pl.DataFrame({"session": [date(2020, 1, 1) + timedelta(days=i) for i in range(DAYS)]})


def market_and_factors(seed: int) -> tuple[np.ndarray, pl.DataFrame, pl.DataFrame]:
    generator = np.random.default_rng(seed)
    market = generator.normal(0.0004, 0.01, DAYS)
    sessions = SESSIONS.get_column("session")
    market_frame = pl.DataFrame({"session": sessions, "market": market})
    factor_columns = {name: generator.normal(0, 0.005, DAYS) for name in FACTORS}
    factor_columns["mkt_rf"] = market - 0.0001
    factors = pl.DataFrame({"date": sessions, "rf": np.full(DAYS, 0.0001), **factor_columns})
    return market, market_frame, factors


def test_market_model_recovers_a_lagged_response_through_dimson_betas() -> None:
    market, market_frame, factors = market_and_factors(seed=1)
    noise = np.random.default_rng(2).normal(0, 0.002, DAYS)
    lagged = np.concatenate([[0.0], market[:-1]])
    # Half of the response arrives a session late, as for a thinly traded stock.
    ret = 0.0002 + 0.6 * market + 0.6 * lagged + noise
    returns = pl.DataFrame(
        {"security": "s", "session": SESSIONS.get_column("session"), "ret": ret, "gap": 0}
    )
    result = abnormal_returns(returns, market_frame, factors, SESSIONS)
    estimated = result.filter(pl.col("observations") >= MIN_OBSERVATIONS)
    assert estimated.height > 0
    last = estimated.row(-1, named=True)
    assert last["beta"] == pytest.approx(1.2, abs=0.05)
    assert last["alpha"] == pytest.approx(0.0002, abs=0.0005)
    assert last["idiosyncratic_vol"] == pytest.approx(0.002, rel=0.2)
    # Before enough history there is no estimate and no abnormal return.
    first = result.row(0, named=True)
    assert first["beta"] is None and first["ar_market"] is None


def test_estimates_use_only_sessions_before_the_window_end() -> None:
    _, market_frame, factors = market_and_factors(seed=3)
    ret = np.random.default_rng(4).normal(0, 0.01, DAYS)
    returns = pl.DataFrame(
        {"security": "s", "session": SESSIONS.get_column("session"), "ret": ret, "gap": 0}
    )
    base = abnormal_returns(returns, market_frame, factors, SESSIONS)
    # A shock in the last WINDOW_END sessions cannot change the estimate for the final session.
    shocked = ret.copy()
    shocked[-WINDOW_END + 1 :] += 0.5
    changed = abnormal_returns(
        returns.with_columns(pl.Series("ret", shocked)), market_frame, factors, SESSIONS
    )
    assert base.row(-1, named=True)["beta"] == pytest.approx(changed.row(-1, named=True)["beta"])


def test_returns_over_gaps_are_compared_with_the_compounded_market() -> None:
    market, market_frame, factors = market_and_factors(seed=5)
    ret = 1.0 * market
    frame = pl.DataFrame(
        {"security": "s", "session": SESSIONS.get_column("session"), "ret": ret, "gap": 0}
    )
    # The last session's return spans it and the session before, which had no trade.
    spanned = (1 + market[-2]) * (1 + market[-1]) - 1
    last_session = pl.DataFrame(
        {
            "security": ["s"],
            "session": [SESSIONS.get_column("session")[-1]],
            "ret": [spanned],
            "gap": [1],
        }
    )
    frame = pl.concat([frame.slice(0, DAYS - 2), last_session], how="vertical_relaxed")
    result = abnormal_returns(frame, market_frame, factors, SESSIONS)
    last = result.row(-1, named=True)
    assert last["market_ret"] == pytest.approx(spanned)
    assert last["ar_market"] == pytest.approx(0.0, abs=0.002)
