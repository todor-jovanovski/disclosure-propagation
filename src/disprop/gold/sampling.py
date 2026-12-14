"""Seeded, stratified sampling for the Gold set (spec 9.1, ADR-0012).

Every random choice is a hash of the seed, a purpose and a unit's key, so a draw does not depend on
the order in which rows are read, and units added to a frame leave the others' numbers unchanged.
Firms are split first: a firm's units are all development or all test, and 30% of firms go to
development. Each split's sample is then drawn on its own, so the 30/70 sizes are exact. Within a
split, explicit strata get their allocation, and implicit strata (sector and size) are spread by
systematic sampling over each explicit stratum sorted by them.
"""

import hashlib
from collections.abc import Hashable, Mapping, Sequence
from datetime import date
from functools import cache
from importlib.resources import files
from typing import Any

import polars as pl

SEED = 20261214
DEVELOPMENT_SHARE = 0.3
BLIND_SHARE = 0.2
DEVELOPMENT = "development"
TEST = "test"
SPLITS = (DEVELOPMENT, TEST)
# The Final holdout starts three months after the latest Research model cutoff (spec 8, 13).
FINAL_HOLDOUT_START = date(2024, 11, 1)
# Eras by first day: before and after COVID, up to the holdout, and the holdout itself; the two
# months between the Training cutoff and the holdout belong to the third, so no unit falls outside.
ERAS: tuple[tuple[str, date], ...] = (
    ("2015-2019", date(2015, 1, 1)),
    ("2020-2022", date(2020, 1, 1)),
    ("2023-cutoff", date(2023, 1, 1)),
    ("holdout", FINAL_HOLDOUT_START),
)
UNKNOWN_SECTOR = "Unknown"


def uniform(seed: int, purpose: str, key: object) -> float:
    """A number in [0, 1) fixed by the seed, the purpose and the key."""
    digest = hashlib.sha256(f"{seed}:{purpose}:{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def uniform_expr(seed: int, purpose: str, column: str) -> pl.Expr:
    return pl.col(column).map_elements(
        lambda key: uniform(seed, purpose, key), return_dtype=pl.Float64
    )


def era(day: date) -> str:
    """The era a date belongs to; dates before the first era belong to it."""
    name = ERAS[0][0]
    for candidate, start in ERAS:
        if day >= start:
            name = candidate
    return name


def era_expr(column: str) -> pl.Expr:
    expression = pl.lit(ERAS[0][0])
    for name, start in ERAS[1:]:
        expression = pl.when(pl.col(column) >= start).then(pl.lit(name)).otherwise(expression)
    return expression


def split_of(cik: int, seed: int = SEED) -> str:
    """The split of a firm: development for a random 30% of firms, test for the others."""
    return DEVELOPMENT if uniform(seed, "split", cik) < DEVELOPMENT_SHARE else TEST


def split_expr(seed: int = SEED) -> pl.Expr:
    return pl.col("cik").map_elements(lambda cik: split_of(cik, seed), return_dtype=pl.String)


@cache
def _sector_ranges() -> tuple[tuple[int, int, str], ...]:
    """The Fama-French 12 industries' SIC ranges, from the definition in disprop/terms."""
    ranges: list[tuple[int, int, str]] = []
    industry = ""
    text = files("disprop.terms").joinpath("fama_french_12.txt").read_text()
    for line in text.splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        if not line.startswith(" " * 4):
            industry = line.split()[1]
            continue
        low, high = line.strip().split("-")
        ranges.append((int(low), int(high), industry))
    return tuple(ranges)


def sector(sic: str | None) -> str:
    """The Fama-French 12 industry of a SIC code; a code in no range is Other."""
    if sic is None or not sic.strip().isdigit():
        return UNKNOWN_SECTOR
    code = int(sic)
    for low, high, industry in _sector_ranges():
        if low <= code <= high:
            return industry
    return "Other"


def sector_expr(column: str) -> pl.Expr:
    return pl.col(column).map_elements(sector, return_dtype=pl.String, skip_nulls=False)


def allocate[K: Hashable](total: int, weights: Mapping[K, float], minimum: int = 0) -> dict[K, int]:
    """Split a total over keys in proportion to their weights, by largest remainders.

    Each key with a positive weight first gets `minimum`, as far as the total allows, in order of
    weight; the rest is shared in proportion.
    """
    keys = [key for key, weight in weights.items() if weight > 0]
    shares = dict.fromkeys(weights, 0)
    if not keys or total <= 0:
        return shares
    floor = min(minimum, total // len(keys))
    for key in keys:
        shares[key] = floor
    rest = total - floor * len(keys)
    weight_sum = sum(weights[key] for key in keys)
    exact = {key: rest * weights[key] / weight_sum for key in keys}
    for key in keys:
        shares[key] += int(exact[key])
    left = total - sum(shares.values())
    by_remainder = sorted(keys, key=lambda key: (-(exact[key] - int(exact[key])), str(key)))
    for key in by_remainder[:left]:
        shares[key] += 1
    return shares


def systematic(
    frame: pl.DataFrame, size: int, order: Sequence[str], seed: int, purpose: str
) -> pl.DataFrame:
    """`size` rows at equal intervals through the frame sorted by `order`, from a random start.

    Ties in `order` are broken by each row's key, so the draw is spread over the sorted columns
    (implicit strata) and random within them. The frame needs a `key` column.
    """
    if size >= frame.height:
        return frame
    if size <= 0:
        return frame.clear()
    ordered = frame.with_columns(uniform_expr(seed, purpose, "key").alias("_tiebreak")).sort(
        [*order, "_tiebreak"]
    )
    interval = frame.height / size
    start = uniform(seed, purpose, "start") * interval
    rows = [int(start + step * interval) for step in range(size)]
    return ordered[rows].drop("_tiebreak")


def stratified(
    frame: pl.DataFrame,
    allocation: Mapping[tuple[Any, ...], int],
    by: Sequence[str],
    order: Sequence[str],
    seed: int,
    purpose: str,
) -> pl.DataFrame:
    """Each explicit stratum's allocated rows, drawn systematically.

    Adds `stratum`, the explicit stratum's values joined by "/", `stratum_population`, its size in
    the frame, and `stratum_sample`, the rows drawn from it; their ratio is a row's chance of being
    drawn.
    """
    parts: list[pl.DataFrame] = []
    for key, group in frame.group_by(list(by), maintain_order=True):
        label = "/".join(str(value) for value in key)
        drawn = systematic(group, allocation.get(tuple(key), 0), order, seed, f"{purpose}/{label}")
        parts.append(
            drawn.with_columns(
                pl.lit(label).alias("stratum"),
                pl.lit(group.height, pl.Int64).alias("stratum_population"),
                pl.lit(drawn.height, pl.Int64).alias("stratum_sample"),
            )
        )
    if not parts:
        return frame.clear().with_columns(
            pl.lit(None, pl.String).alias("stratum"),
            pl.lit(None, pl.Int64).alias("stratum_population"),
            pl.lit(None, pl.Int64).alias("stratum_sample"),
        )
    return pl.concat(parts)


def blind_keys(keys: Sequence[str], seed: int, purpose: str) -> set[str]:
    """A random fifth of the keys, rounded: the items labeled without the pre-fill."""
    count = round(len(keys) * BLIND_SHARE)
    ranked = sorted(keys, key=lambda key: (uniform(seed, f"blind/{purpose}", key), key))
    return set(ranked[:count])
