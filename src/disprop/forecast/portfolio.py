"""Portfolio Impact ranges and the synthetic portfolios their coverage is shown on (spec 12).

An Event's impact on a portfolio is the weighted sum of its holdings' outcomes, whose errors move
together, since one disclosure, or one busy day, reaches them all. The range resamples whole groups
of past errors: each draw takes one historical group, an Event for a single disclosure's impact or
a Day 0 date for a day's or a week's, and gives each holding the error of a different firm of that
group in the same kind, its own Event's Source or a Target. So the draws keep the group's common
component without a model of it. An error is standardized by half the width of its forecast's 80%
range and multiplied back by the holding's, so a volatile holding takes a volatile firm's share of
it.

Coverage is shown on three families of synthetic portfolios: random, concentrated in one sector,
and index-like.
"""

from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import polars as pl

FAMILIES = ("random", "sector", "index")
# The kinds an error may have: of a Source's own reaction, or of a Target's Transfer.
KINDS = ("source", "target")


@dataclass(frozen=True)
class ErrorPool:
    """Past standardized errors by group and kind.

    `errors` holds them in one array, sorted by kind and group; `starts` and `counts` where each
    kind's (row) and group's (column) errors lie in it.
    """

    errors: np.ndarray
    starts: np.ndarray
    counts: np.ndarray

    @classmethod
    def of(cls, groups: np.ndarray, kinds: np.ndarray, errors: np.ndarray) -> "ErrorPool":
        """From each error's group (0 to n - 1) and kind (an index into `KINDS`)."""
        width = int(groups.max()) + 1 if len(groups) else 0
        key = kinds * width + groups
        order = np.argsort(key, kind="stable")
        counts = np.bincount(key, minlength=len(KINDS) * width).reshape(len(KINDS), width)
        starts = (np.cumsum(counts) - counts.ravel()).reshape(counts.shape)
        return cls(errors[order], starts, counts)

    def draw(
        self, chosen: np.ndarray, kinds: np.ndarray, generator: np.random.Generator
    ) -> np.ndarray:
        """One error per chosen group (row) and holding (column), of the holding's kind.

        Holdings of a kind take different errors of the group, from a random one on: the same
        error twice would make two holdings move as one. Where a group has too few, the rest take
        theirs from the next row's group, and so on.
        """
        drawn = np.empty((len(chosen), len(kinds)))
        for number, name in enumerate(KINDS):
            holdings = np.flatnonzero(kinds == number)
            if not len(holdings):
                continue
            # A kind without any past error borrows the other's.
            kind = number if self.counts[number].any() else 1 - number
            counts, starts = self.counts[kind], self.starts[kind]
            offset = generator.integers(0, 2**31, size=len(chosen))
            for position, holding in enumerate(holdings):
                remaining = np.full(len(chosen), position)
                group = chosen.copy()
                shift = 0
                while (short := remaining >= counts[group]).any():
                    shift += 1
                    remaining[short] -= counts[group[short]]
                    group = np.where(short, np.roll(chosen, -shift), group)
                    if shift > len(chosen):
                        raise RuntimeError(f"no chosen group holds an error of a {name}")
                place = (offset + remaining) % counts[group]
                drawn[:, holding] = self.errors[starts[group] + place]
        return drawn


@dataclass(frozen=True)
class Affected:
    """A portfolio's holdings that an Event or a day reaches: each one's weight, its forecast
    median, half the width of its 80% range, and its kind."""

    weights: np.ndarray
    medians: np.ndarray
    halves: np.ndarray
    kinds: np.ndarray


def impact_draws(
    holdings: Affected, pool: ErrorPool, chosen: np.ndarray, generator: np.random.Generator
) -> np.ndarray:
    """Draws of the impact on a portfolio, one for each chosen historical group."""
    errors = pool.draw(chosen, holdings.kinds, generator)
    return (holdings.medians + errors * holdings.halves) @ holdings.weights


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
    firms = universe.filter(pl.col("market_cap").is_not_null()).sort("cik")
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
            for _, group in firms.group_by("sector", maintain_order=True)
            if group.height >= size
        ]
        for _ in range(count if sectors else 0):
            members = sectors[int(generator.integers(len(sectors)))]
            chosen = generator.choice(members, size=size, replace=False)
            portfolios.append(
                SyntheticPortfolio("sector", chosen.tolist(), np.full(size, 1 / size))
            )
    if "index" in families:
        largest = firms.sort("market_cap", "cik", descending=[True, False]).head(index_size)
        caps = largest.get_column("market_cap").to_numpy()
        portfolios.append(
            SyntheticPortfolio("index", largest.get_column("cik").to_list(), caps / caps.sum())
        )
    return portfolios
