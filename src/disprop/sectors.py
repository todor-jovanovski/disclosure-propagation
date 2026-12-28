"""Fama-French 12 industries of SIC codes: the sector of Gold set strata and forecasting features.

The definition is Kenneth French's (`disprop/terms/fama_french_12.txt`). A SIC code is four digits,
as SEC assigns them; a code in no range belongs to Other, and a missing code is Unknown.
"""

from functools import cache
from importlib.resources import files

import polars as pl

UNKNOWN_SECTOR = "Unknown"
OTHER_SECTOR = "Other"


@cache
def _sector_ranges() -> tuple[tuple[int, int, str], ...]:
    """The industries' SIC ranges, from the definition in disprop/terms."""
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


# The twelve industries, in Kenneth French's order.
SECTORS = (*dict.fromkeys(industry for _, _, industry in _sector_ranges()), OTHER_SECTOR)


def _industry(code: int) -> str:
    for low, high, industry in _sector_ranges():
        if low <= code <= high:
            return industry
    return OTHER_SECTOR


@cache
def _sectors() -> dict[str, str]:
    """Every four-digit SIC code's industry."""
    return {f"{code:04d}": _industry(code) for code in range(10_000)}


def sector(sic: str | None) -> str:
    """The Fama-French 12 industry of a SIC code."""
    return UNKNOWN_SECTOR if sic is None else _sectors().get(sic, UNKNOWN_SECTOR)


def sector_expr(column: str) -> pl.Expr:
    code = pl.col(column)
    return (
        pl.when(code.is_null())
        .then(pl.lit(UNKNOWN_SECTOR))
        .otherwise(code.replace_strict(_sectors(), default=pl.lit(UNKNOWN_SECTOR)))
    )
