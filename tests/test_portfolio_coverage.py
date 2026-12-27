"""Portfolio ranges on made-up days whose truth is known (H4c)."""

from datetime import date, timedelta

import numpy as np
import polars as pl
import pytest

from disprop.forecast.portfolio_coverage import firm_days, portfolio_coverage, portfolio_ranges

FIRMS = 300


def _forecasts(rng: np.random.Generator, sessions: int, common: float) -> pl.DataFrame:
    """Calibrated forecasts whose errors share a component of the day."""
    rows = []
    for number in range(sessions):
        day = date(2020, 1, 1) + timedelta(days=number)
        shared = rng.normal()
        # Some days reach a few firms, some a hundred.
        reached = rng.choice(FIRMS, size=int(rng.choice([4, 30, 100])), replace=False)
        for position, cik in enumerate(reached):
            spread = 0.01 * (1 + cik % 5)
            error = common * shared + np.sqrt(1 - common**2) * rng.normal()
            median = 0.2 * spread * rng.normal()
            rows.append(
                {
                    "session": day,
                    "ordinal": number,
                    "vix_tercile": 1 + number % 3,
                    "cik": int(cik),
                    "role": "source" if position == 0 else "supplier",
                    "q50": median,
                    "lower_80": median - 1.2816 * spread,
                    "upper_80": median + 1.2816 * spread,
                    "outcome": median + spread * error,
                    "resolved": number,
                }
            )
    return pl.DataFrame(rows)


def _universe() -> pl.DataFrame:
    return pl.DataFrame(
        [
            {"year": year, "cik": cik, "market_cap": 1e9 * (1 + cik), "sector": f"s{cik % 3}"}
            for year in (2021, 2022, 2023)
            for cik in range(FIRMS)
        ]
    )


@pytest.mark.parametrize("common", [0.0, 0.6])
def test_ranges_cover_whether_or_not_errors_move_together(common: float) -> None:
    days = firm_days(_forecasts(np.random.default_rng(1), 1300, common))
    found = portfolio_coverage(portfolio_ranges(days, _universe(), 2021))
    assert set(found.get_column("family")) == {"random", "sector", "index"}
    for row in found.iter_rows(named=True):
        assert row["coverage"] == pytest.approx(row["nominal"], abs=0.035), row


def test_a_range_draws_only_errors_known_by_its_session() -> None:
    forecasts = _forecasts(np.random.default_rng(2), 500, 0.0)
    known = portfolio_ranges(firm_days(forecasts), _universe(), 2021)
    # Two months' outcomes, far off, that all resolve on day 402: the ranges until then ignore them.
    unknown = pl.col("ordinal").is_between(340, 400)
    late = forecasts.with_columns(
        pl.when(unknown).then(5.0).otherwise("outcome").alias("outcome"),
        pl.when(unknown).then(402).otherwise("resolved").alias("resolved"),
    )
    found = portfolio_ranges(firm_days(late), _universe(), 2021)

    def widest(ranges: pl.DataFrame, *ordinals: int) -> float:
        width = (pl.col("upper_95") - pl.col("lower_95")).max()
        return ranges.filter(pl.col("ordinal").is_in(ordinals)).select(width).item()

    assert widest(found, 401, 402) < 2 * widest(known, 401, 402)
    assert widest(found, 403) > 2 * widest(known, 403)


def test_a_firm_reached_twice_moves_once_and_its_own_event_comes_first() -> None:
    day = {"session": date(2021, 5, 3), "ordinal": 1, "vix_tercile": 1, "cik": 1, "resolved": 1}
    forecasts = pl.DataFrame(
        [
            {**day, "role": "supplier", "q50": 0.02, "lower_80": -0.02, "upper_80": 0.06,
             "outcome": 0.03},
            {**day, "role": "customer", "q50": 0.0, "lower_80": -0.04, "upper_80": 0.04,
             "outcome": 0.03},
            {**day, "cik": 2, "role": "source", "q50": 0.0, "lower_80": -0.1, "upper_80": 0.1,
             "outcome": -0.05},
            {**day, "cik": 2, "role": "supplier", "q50": 0.5, "lower_80": 0.4, "upper_80": 0.6,
             "outcome": -0.05},
        ]
    )  # fmt: skip
    rows = firm_days(forecasts).sort("cik")
    assert rows.select("cik", "kind").rows() == [(1, "target"), (2, "source")]
    assert rows.item(0, "median") == pytest.approx(0.01)
    assert rows.item(0, "error") == pytest.approx(0.02 / 0.04)
    assert rows.item(1, "error") == pytest.approx(-0.5)
