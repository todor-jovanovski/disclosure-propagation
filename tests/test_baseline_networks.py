from datetime import date, timedelta

import numpy as np
import polars as pl

from disprop.baseline_networks import top_partners
from disprop.steps.networks import correlation_partners


def test_partners_are_the_most_correlated_companies_with_enough_returns() -> None:
    generator = np.random.default_rng(1)
    common = generator.normal(size=252)
    window = np.column_stack(
        [
            common + 0.1 * generator.normal(size=252),
            common + 0.5 * generator.normal(size=252),
            generator.normal(size=252),
            common.copy(),
        ]
    )
    window[100:, 3] = np.nan  # too few returns to count

    found = top_partners(window, [0], top=2)

    assert [(source, partner, rank) for source, partner, rank, _ in found] == [
        (0, 1, 1),
        (0, 2, 2),
    ]
    assert found[0][3] > 0.8


def test_partners_are_taken_21_sessions_before_each_day0() -> None:
    sessions = [date(2020, 1, 1) + timedelta(days=index) for index in range(300)]
    generator = np.random.default_rng(2)
    market = generator.normal(size=300)
    rows = [
        {"cik": cik, "session": session, "ret": float(market[index] * weight + noise)}
        for cik, weight in ((1, 1.0), (2, 1.0), (3, 0.0))
        for index, (session, noise) in enumerate(
            zip(sessions, generator.normal(scale=0.3, size=300), strict=True)
        )
    ]
    events = pl.DataFrame({"cik": [1, 1], "day0": [sessions[290], sessions[100]]})

    partners = correlation_partners(pl.DataFrame(rows), events)

    # The early Event lacks a full window and has no partners.
    assert partners.get_column("as_of").unique().to_list() == [sessions[269]]
    assert partners.filter(pl.col("rank") == 1).get_column("partner").to_list() == [2]
