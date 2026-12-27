"""How forecasts are scored and compared (spec 12, 13).

Quantile forecasts are scored by pinball loss, intervals by their width, coverage and interval
score (Gneiting and Raftery 2007). Forecasts are compared pairwise with Diebold and Mariano's
(1995) test in the small-sample form of Harvey, Leybourne and Newbold (1997), and all together with
the Model Confidence Set of Hansen, Lunde and Nason (2011).

Forecasts made for one session share its news and its market, so their errors move together and
none of them is an observation of its own: the tests see one number a session. Losses are averaged
within each session first, as Gu, Kelly and Xiu (2020) adapt Diebold and Mariano's test to stocks.
Coverage is tested in the same way (`session_coverage_test`): the tests of Kupiec (1995) and
Christoffersen (1998) take a series of single independent forecasts (`coverage_test`), which a
portfolio's daily range gives, while a Calibration group holds many forecasts a session.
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
    forecasts: int
    misses: int
    coverage: float
    # The p-values that coverage is nominal, that misses do not cluster in time, and both.
    coverage_p: float
    independence_p: float
    conditional_p: float


def session_means(sessions: np.ndarray, values: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The sessions in order, and the mean of the values of each one's forecasts."""
    days, position = np.unique(sessions, return_inverse=True)
    return days, np.bincount(position, weights=values) / np.bincount(position)


def _long_run_variance(series: np.ndarray, horizon: int) -> float:
    """The variance of a mean-zero series' sum when each value spans `horizon` sessions.

    Values less than a horizon apart share sessions, so their autocovariances count in full, as in
    Diebold and Mariano (1995): weighing them down as Newey and West (1987) do rejects a true null
    twice too often at our horizons (docs/thesis/notes.md, chapter 7). Their weights serve only
    where the full sum is not positive.
    """
    lags = range(1, min(horizon, len(series)))
    own = float(series @ series)
    shared = [2 * float(series[lag:] @ series[:-lag]) for lag in lags]
    full = own + sum(shared)
    if full > 0:
        return full
    return own + sum(
        (1 - lag / horizon) * covariance for lag, covariance in zip(lags, shared, strict=True)
    )


def session_coverage_test(
    covered: np.ndarray, sessions: np.ndarray, nominal: float, horizon: int = 1
) -> CoverageTest:
    """Tests of the coverage of many forecasts a session, whose misses may move together.

    `covered` holds each forecast's hit in any order, `sessions` the ordinal of the session it was
    made for, and `horizon` the sessions its outcome spans, over which misses may stay dependent.

    - Coverage: the misses beyond the expected share, summed by session, against their long-run
      standard error, which is never taken below that of independent forecasts, so that a small
      group without a miss is no proof of anything.
    - Independence: whether a session with many misses follows another at least `horizon` sessions
      earlier, whose outcomes were known by then.
    - Both at once: the sum of the two squared statistics, as Christoffersen adds his.
    """
    misses = ~np.asarray(covered, dtype=bool)
    expected = 1 - nominal
    days, position = np.unique(np.asarray(sessions), return_inverse=True)
    counts = np.bincount(position).astype(float)
    missed = np.bincount(position, weights=misses)
    rate = float(misses.mean())
    excess = float(np.sum(missed - expected * counts))
    variance = max(
        _long_run_variance(missed - rate * counts, horizon),
        len(misses) * expected * nominal,
    )
    unconditional = excess / np.sqrt(variance)
    deviations = missed / counts - rate
    earlier = np.searchsorted(days, days - horizon, side="right") - 1
    paired = earlier >= 0
    products = deviations[paired] * deviations[earlier[paired]]
    spread = _long_run_variance(products, horizon)
    clustering = float(products.sum() / np.sqrt(spread)) if spread > 0 else 0.0
    return CoverageTest(
        forecasts=len(misses),
        misses=int(misses.sum()),
        coverage=1 - rate,
        coverage_p=float(2 * stats.norm.sf(abs(unconditional))),
        independence_p=float(2 * stats.norm.sf(abs(clustering))),
        conditional_p=float(stats.chi2.sf(unconditional**2 + clustering**2, 2)),
    )


def _log_likelihood(count: float, total: float, probability: float) -> float:
    """The log-likelihood of `count` successes in `total` Bernoulli trials, zero terms dropped."""
    value = 0.0
    if count > 0:
        value += count * np.log(probability)
    if total - count > 0:
        value += (total - count) * np.log(1 - probability)
    return value


def coverage_test(covered: np.ndarray, nominal: float) -> CoverageTest:
    """Kupiec's and Christoffersen's tests of a series of single forecasts, in time order.

    A miss is the "hit" of value-at-risk backtesting; its expected rate is 1 - nominal.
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
        forecasts=total,
        misses=count,
        coverage=1 - observed,
        coverage_p=float(stats.chi2.sf(pof, 1)),
        independence_p=float(stats.chi2.sf(independence, 1)),
        conditional_p=float(stats.chi2.sf(pof + independence, 2)),
    )


def diebold_mariano(
    loss_a: np.ndarray, loss_b: np.ndarray, horizon: int = 1
) -> tuple[float, float]:
    """The statistic and two-sided p-value of equal expected loss; negative favours `loss_a`.

    The variance of the mean loss difference counts the `horizon - 1` autocovariances of outcomes
    that overlap, and the statistic carries Harvey, Leybourne and Newbold's correction, compared
    with Student's t.
    """
    difference = np.asarray(loss_a) - np.asarray(loss_b)
    total = len(difference)
    if not difference.any():
        return 0.0, 1.0
    variance = _long_run_variance(difference - difference.mean(), horizon) / total
    statistic = difference.mean() / np.sqrt(variance / total)
    correction = np.sqrt((total + 1 - 2 * horizon + horizon * (horizon - 1) / total) / total)
    corrected = statistic * correction
    return float(corrected), float(2 * stats.t.sf(abs(corrected), total - 1))


def model_confidence_set(
    losses: Mapping[str, np.ndarray], size: float = 0.1, reps: int = 1000, seed: int = 0
) -> dict[str, float]:
    """Each model's MCS p-value; the set at level `size` holds those above it.

    Models whose losses are the same throughout, as two whose boosting stopped at once, stand or
    fall together: the test divides by the spread of their difference, so it sees one of them.
    """
    from arch.bootstrap import MCS

    twins: dict[str, str] = {}
    names: list[str] = []
    for name, series in losses.items():
        same = next((one for one in names if np.array_equal(losses[one], series)), None)
        if same is None:
            names.append(name)
        twins[name] = same or name
    if len(names) == 1:
        return dict.fromkeys(losses, 1.0)
    matrix = np.column_stack([np.asarray(losses[name], dtype=float) for name in names])
    mcs = MCS(matrix, size=size, reps=reps, method="r", bootstrap="stationary", seed=seed)
    mcs.compute()
    p_values = mcs.pvalues.iloc[:, 0]
    found = {names[int(index)]: float(value) for index, value in p_values.items()}
    return {name: found[twin] for name, twin in twins.items()}
