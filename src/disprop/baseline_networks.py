"""Baseline networks to compare the extracted one against (spec 5.7).

The return-correlation network gives each Source, as of 21 sessions before the Day 0 of each of its
Events, the companies whose daily returns correlated most with its own over the 252 sessions
before then. Returns are those of the Universe; a company needs most of the window's returns, and
its missing days count as average days, which shrinks its correlations slightly toward zero.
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


def top_partners(
    window: np.ndarray, sources: Sequence[int], top: int = TOP_PARTNERS
) -> list[tuple[int, int, int, float]]:
    """The `top` most correlated other columns of each source column of a returns window.

    Returns (source column, partner column, rank, correlation) for columns with enough returns.
    """
    valid = np.isfinite(window)
    counts = valid.sum(axis=0)
    enough = counts >= MIN_OBSERVATIONS
    means = np.where(valid, window, 0.0).sum(axis=0) / np.maximum(counts, 1)
    centered = np.where(valid, window - means, 0.0)
    norms = np.sqrt((centered**2).sum(axis=0))
    usable = enough & (norms > 0)
    standardized = np.divide(centered, norms, out=np.zeros_like(centered), where=usable)
    found = []
    for source in sources:
        if not usable[source]:
            continue
        correlations = standardized[:, source] @ standardized
        correlations[~usable] = -np.inf
        correlations[source] = -np.inf
        order = np.argsort(-correlations)[:top]
        found.extend(
            (source, int(partner), rank, float(correlations[partner]))
            for rank, partner in enumerate(order, 1)
            if np.isfinite(correlations[partner])
        )
    return found
