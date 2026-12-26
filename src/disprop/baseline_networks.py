"""Baseline networks to compare the extracted one against (spec 5.7).

The return-correlation network gives each Source, as of 21 sessions before the Day 0 of each of its
Events, the companies whose daily returns correlated most with its own over the 252 sessions
before then. Returns are those of the Universe; a company needs most of the window's returns, and
its missing days count as average days, which shrinks its correlations slightly toward zero.
`pair_correlations` measures given pairs the same way, on any Day 0.
"""

from collections.abc import Sequence

import numpy as np
import polars as pl

WINDOW_SESSIONS = 252
# Sessions between the end of the window and Day 0.
LEAD_SESSIONS = 21
MIN_OBSERVATIONS = 200
TOP_PARTNERS = 20


def return_matrix(returns: pl.DataFrame) -> tuple[list, list[int], np.ndarray]:
    """Sessions, companies and their daily returns as a matrix with NaN where none exists.

    `returns` holds (cik, session, ret).
    """
    wide = (
        returns.drop_nulls("ret")
        .pivot(on="cik", index="session", values="ret", aggregate_function="first")
        .sort("session")
    )
    sessions = wide.get_column("session").to_list()
    ciks = [int(column) for column in wide.columns[1:]]
    matrix = wide.drop("session").to_numpy().astype(np.float64)
    return sessions, ciks, matrix


def _standardized(window: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """A returns window's columns centred and scaled to unit length, so that two columns' product
    is their correlation, and which columns have enough returns."""
    valid = np.isfinite(window)
    counts = valid.sum(axis=0)
    means = np.where(valid, window, 0.0).sum(axis=0) / np.maximum(counts, 1)
    centered = np.where(valid, window - means, 0.0)
    norms = np.sqrt((centered**2).sum(axis=0))
    usable = (counts >= MIN_OBSERVATIONS) & (norms > 0)
    return np.divide(centered, norms, out=np.zeros_like(centered), where=usable), usable


def _correlations(window: np.ndarray, sources: Sequence[int] | np.ndarray) -> np.ndarray:
    """Each source column's correlation with every column, minus infinity where either has too few
    returns and with itself."""
    standardized, usable = _standardized(window)
    rows = standardized[:, sources].T @ standardized
    rows[:, ~usable] = -np.inf
    rows[~usable[sources]] = -np.inf
    rows[np.arange(len(sources)), sources] = -np.inf
    return rows


def top_partners(
    window: np.ndarray, sources: Sequence[int], top: int = TOP_PARTNERS
) -> list[tuple[int, int, int, float]]:
    """The `top` most correlated other columns of each source column of a returns window.

    Returns (source column, partner column, rank, correlation) for columns with enough returns.
    """
    return [
        (source, int(partner), rank, float(correlations[partner]))
        for source, correlations in zip(sources, _correlations(window, sources), strict=True)
        for rank, partner in enumerate(np.argsort(-correlations)[:top], 1)
        if np.isfinite(correlations[partner])
    ]


def pair_correlations(
    returns: pl.DataFrame,
    pairs: pl.DataFrame,
    calendar: pl.DataFrame,
    top: int = TOP_PARTNERS,
) -> pl.DataFrame:
    """Each pair with its firms' return correlation over the window before Day 0, and whether the
    firm is then among the Source's `top` partners; null where the window or either is too short.

    `returns` holds the Universe's (cik, session, ret), `pairs` a `source_cik`, `cik` and `day0`,
    and `calendar` every `session`, so that a Day 0 still to come has its window too.
    """
    sessions, ciks, matrix = return_matrix(returns)
    ends = pl.DataFrame({"_until": sessions, "_end": np.arange(len(sessions))})
    rows = (
        calendar.select(pl.col("session").sort().alias("day0"))
        .with_columns(pl.col("day0").shift(LEAD_SESSIONS).alias("_until"))
        .join(ends, on="_until")
    )
    columns = pl.DataFrame({"cik": ciks, "_column": np.arange(len(ciks))})
    placed = (
        pairs.with_row_index("_row")
        .join(rows.filter(pl.col("_end") >= WINDOW_SESSIONS - 1), on="day0")
        .join(columns, on="cik")
        .join(columns.rename({"cik": "source_cik", "_column": "_source"}), on="source_cik")
    )
    correlation = np.full(pairs.height, np.nan)
    partner = np.zeros(pairs.height, dtype=bool)
    for (end,), group in placed.partition_by("_end", as_dict=True).items():
        window = matrix[int(end) - WINDOW_SESSIONS + 1 : int(end) + 1]
        sources, position = np.unique(group.get_column("_source").to_numpy(), return_inverse=True)
        found = _correlations(window, sources)
        # The `top`-th highest correlation of each source.
        ranked = np.partition(found, -top, axis=1)[:, -top] if found.shape[1] > top else -np.inf
        threshold = np.broadcast_to(ranked, len(sources))[position]
        values = found[position, group.get_column("_column").to_numpy()]
        at = group.get_column("_row").to_numpy()
        # Rounded past the products' own error, which changes with the matrix's shape.
        correlation[at] = np.where(np.isfinite(values), np.round(values, 9), np.nan)
        partner[at] = np.isfinite(values) & (values >= threshold)
    return pairs.with_columns(
        pl.Series("return_correlation", correlation, nan_to_null=True),
        pl.Series("correlation_partner", partner),
    ).with_columns(
        pl.when(pl.col("return_correlation").is_not_null()).then(pl.col("correlation_partner"))
    )
