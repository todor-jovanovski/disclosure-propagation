"""How forecasts are scored and compared (spec 12, 13).

Quantile forecasts are scored by pinball loss, intervals by their width, coverage and interval
score (Gneiting and Raftery 2007). Coverage is tested with Kupiec's (1995) proportion of failures
and Christoffersen's (1998) independence and conditional coverage tests, forecasts are compared
pairwise with Diebold and Mariano's (1995) test in the small-sample form of Harvey, Leybourne and
Newbold (1997), and all together with the Model Confidence Set of Hansen, Lunde and Nason (2011).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import numpy as np
from scipy import stats


def pinball_loss(y: np.ndarray, quantiles: np.ndarray, levels: Sequence[float]) -> np.ndarray:
    """Each row's pinball loss averaged over the levels (`quantiles` has one column a level)."""
    levels_array = np.asarray(levels)[None, :]
    error = y[:, None] - quantiles
    return np.mean(np.maximum(levels_array * error, (levels_array - 1) * error), axis=1)


def interval_score(y: np.ndarray, lower: np.ndarray, upper: np.ndarray, alpha: float) -> np.ndarray:
    """The interval score of central (1 - alpha) intervals: width plus 2/alpha per unit missed."""
    below = np.clip(lower - y, 0, None)
    above = np.clip(y - upper, 0, None)
    return (upper - lower) + 2 / alpha * (below + above)


@dataclass(frozen=True)
class CoverageTest:
    hits: int
    observations: int
    coverage: float
    kupiec_p: float
    independence_p: float
    conditional_p: float


def _log_likelihood(count: float, total: float, probability: float) -> float:
    """The log-likelihood of `count` successes in `total` Bernoulli trials, zero terms dropped."""
    value = 0.0
    if count > 0:
        value += count * np.log(probability)
    if total - count > 0:
        value += (total - count) * np.log(1 - probability)
    return value


def coverage_test(covered: np.ndarray, nominal: float) -> CoverageTest:
    """Kupiec's and Christoffersen's tests of an interval series' coverage, in time order.

    A miss (not covered) is the "hit" of value-at-risk backtesting; its expected rate is
    1 - nominal.
    """
    misses = ~np.asarray(covered, dtype=bool)
    total = len(misses)
    count = int(misses.sum())
    expected = 1 - nominal
    observed = count / total
    pof = -2 * (_log_likelihood(count, total, expected) - _log_likelihood(count, total, observed))
    previous, current = misses[:-1], misses[1:]
    n00 = int(np.sum(~previous & ~current))
    n01 = int(np.sum(~previous & current))
    n10 = int(np.sum(previous & ~current))
    n11 = int(np.sum(previous & current))
    pi0 = n01 / max(n00 + n01, 1)
    pi1 = n11 / max(n10 + n11, 1)
    pi = (n01 + n11) / max(n00 + n01 + n10 + n11, 1)
    independent = _log_likelihood(n01 + n11, n00 + n01 + n10 + n11, pi)
    markov = _log_likelihood(n01, n00 + n01, pi0) + _log_likelihood(n11, n10 + n11, pi1)
    independence = -2 * (independent - markov)
    return CoverageTest(
        hits=count,
        observations=total,
        coverage=1 - observed,
        kupiec_p=float(stats.chi2.sf(pof, 1)),
        independence_p=float(stats.chi2.sf(independence, 1)),
        conditional_p=float(stats.chi2.sf(pof + independence, 2)),
    )


def diebold_mariano(
    loss_a: np.ndarray, loss_b: np.ndarray, horizon: int = 1
) -> tuple[float, float]:
    """The statistic and two-sided p-value of equal expected loss; negative favours `loss_a`.

    The variance of the mean loss difference is Newey and West's with `horizon - 1` lags, and the
    statistic carries Harvey, Leybourne and Newbold's correction, compared with Student's t.
    """
    difference = np.asarray(loss_a) - np.asarray(loss_b)
    total = len(difference)
    centred = difference - difference.mean()
    variance = centred @ centred / total
    for lag in range(1, horizon):
        weight = 1 - lag / horizon
        variance += 2 * weight * (centred[lag:] @ centred[:-lag]) / total
    statistic = difference.mean() / np.sqrt(variance / total)
    correction = np.sqrt((total + 1 - 2 * horizon + horizon * (horizon - 1) / total) / total)
    corrected = statistic * correction
    return float(corrected), float(2 * stats.t.sf(abs(corrected), total - 1))


def model_confidence_set(
    losses: Mapping[str, np.ndarray], size: float = 0.1, reps: int = 1000, seed: int = 0
) -> dict[str, float]:
    """Each model's MCS p-value; the set at level `size` holds those above it."""
    from arch.bootstrap import MCS

    names = list(losses)
    matrix = np.column_stack([np.asarray(losses[name], dtype=float) for name in names])
    mcs = MCS(matrix, size=size, reps=reps, method="r", bootstrap="stationary", seed=seed)
    mcs.compute()
    p_values = mcs.pvalues.iloc[:, 0]
    return {names[int(index)]: float(value) for index, value in p_values.items()}
