"""Portfolio Impact ranges and the synthetic portfolios their coverage is shown on (spec 12).

An Event's impact on a portfolio is the weighted sum of its holdings' outcomes, whose errors move
together, since one disclosure reaches them all. The range bootstraps whole Events: each draw takes
one historical Event of the same class, Source size tercile and regime, and gives each holding a
residual of that Event's Targets with the holding's role, so the draws keep the Event's common
component without a model of it. Coverage is shown on three families of synthetic portfolios:
random, concentrated in one sector, and index-like.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

FAMILIES = ("random", "sector", "index")


def impact_draws(
    holdings: pl.DataFrame, residuals: pl.DataFrame, draws: int, seed: int
) -> np.ndarray:
    """Draws of an Event's impact on a portfolio.

    `holdings` holds each affected holding's `weight`, `median` (its Expected impact) and
    `role`; `residuals` the historical Events' Target residuals (`event_id`, `role`,
    `residual`) of the Event's stratum.
    """
    generator = np.random.default_rng(seed)
    events = residuals.partition_by("event_id", as_dict=True)
    keys = list(events)
    weights = holdings.get_column("weight").to_numpy()
    medians = holdings.get_column("median").to_numpy()
    roles = holdings.get_column("role").to_list()
    samples = np.empty(draws)
    for draw in range(draws):
        event = events[keys[int(generator.integers(len(keys)))]]
        by_role = {
            role: group.get_column("residual").to_numpy()
            for (role,), group in event.partition_by("role", as_dict=True).items()
        }
        every = event.get_column("residual").to_numpy()
        picked = np.array(
            [generator.choice(by_role.get(role, every)) for role in roles], dtype=float
        )
        samples[draw] = float(weights @ (medians + picked))
    return samples


@dataclass(frozen=True)
class SyntheticPortfolio:
    family: str
    ciks: list[int]
    weights: np.ndarray


def synthetic_portfolios(
    universe: pl.DataFrame,
    seed: int,
    count: int = 100,
    size: int = 20,
    index_size: int = 100,
    families: Sequence[str] = FAMILIES,
) -> list[SyntheticPortfolio]:
    """Portfolios of one day's Universe (`cik`, `market_cap`, `sector`): equally weighted random
    ones, equally weighted ones within a random sector, and the largest firms by market value
    weighted by it."""
    generator = np.random.default_rng(seed)
    firms = universe.filter(pl.col("market_cap").is_not_null())
    ciks = firms.get_column("cik").to_numpy()
    portfolios: list[SyntheticPortfolio] = []
    if "random" in families:
        for _ in range(count):
            chosen = generator.choice(ciks, size=min(size, len(ciks)), replace=False)
            portfolios.append(
                SyntheticPortfolio("random", chosen.tolist(), np.full(len(chosen), 1 / len(chosen)))
            )
    if "sector" in families:
        sectors = [
            group.get_column("cik").to_numpy()
            for _, group in firms.group_by("sector")
            if group.height >= size
        ]
        for _ in range(count):
            members = sectors[int(generator.integers(len(sectors)))]
            chosen = generator.choice(members, size=size, replace=False)
            portfolios.append(
                SyntheticPortfolio("sector", chosen.tolist(), np.full(size, 1 / size))
            )
    if "index" in families:
        largest = firms.sort("market_cap", descending=True).head(index_size)
        caps = largest.get_column("market_cap").to_numpy()
        portfolios.append(
            SyntheticPortfolio("index", largest.get_column("cik").to_list(), caps / caps.sum())
        )
    return portfolios
