"""The Explanatory track's estimators (spec 7.1, 10).

Regressions absorb one fixed effect, the Target's industry by Day 0, and cluster standard errors
by Day 0 and by Target (Cameron, Gelbach and Miller 2011; Petersen 2009), with the small-sample
adjustments of R's fixest: the fixed effect, nested in the Day 0 clusters, adds no parameters, and
every term is scaled by G/(G-1) of the dimension with the fewest clusters, whose count less one is
also the degrees of freedom of t and F tests. Sign matrix cells are tested one-sided where a sign
is predicted, with Benjamini-Hochberg control of the false-discovery rate; cells predicting no
effect are tested for equivalence with two one-sided tests; content's joint contribution with a
Wald test. Placebos resample the inputs: Rewired placebos swap Links' endpoints so every firm keeps
its number of Links, and Pseudo-Events move each Event to a random day of its Source's year
without an Event.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from itertools import combinations

import numpy as np
import polars as pl
from scipy import stats

# Headline claims require t > 3 (Harvey, Liu and Zhu 2016).
HEADLINE_T = 3.0
# The equivalence margin is this share of the mean absolute estimate of the role's
# predicted-nonzero cells (spec 21).
MARGIN_SHARE = 0.1
# Rows of a regression centred and summed at once.
CHUNK = 131_072
# Directions of the scaled design with less than this share of the largest one's variation are
# collinear up to rounding, single precision's included.
COLLINEAR = 1e-9


@dataclass(frozen=True)
class Fit:
    names: list[str]
    coefficients: np.ndarray
    covariance: np.ndarray
    observations: int
    # Clusters in the dimension with the fewest, less one: the tests' degrees of freedom.
    df: int

    @property
    def standard_errors(self) -> np.ndarray:
        return np.sqrt(np.diag(self.covariance))

    @property
    def t_values(self) -> np.ndarray:
        """Not a number for a term without variation, which has no error of its own."""
        errors = self.standard_errors
        return np.divide(
            self.coefficients, errors, out=np.full(len(errors), np.nan), where=errors > 0
        )

    def table(self) -> pl.DataFrame:
        t_values = self.t_values
        return pl.DataFrame(
            {
                "term": self.names,
                "estimate": self.coefficients,
                "se": self.standard_errors,
                "t": t_values,
                "p_two_sided": 2 * stats.t.sf(np.abs(t_values), self.df),
            }
        )


def _codes(labels: np.ndarray) -> np.ndarray:
    return np.unique(labels, return_inverse=True)[1]


def _joint(dimensions: Sequence[np.ndarray]) -> np.ndarray:
    """The codes of the intersection of several clusterings."""
    joint = dimensions[0].astype(np.int64)
    for codes in dimensions[1:]:
        joint = joint * (int(codes.max()) + 1) + codes
    return _codes(joint)


class _Within:
    """A design with its fixed effect absorbed, read in chunks: millions of rows of a hundred
    terms are held once, in single precision, and centred and summed in double."""

    def __init__(self, y: np.ndarray, x: np.ndarray, group: np.ndarray) -> None:
        self.y, self.x, self.group = y, x, group
        counts = np.bincount(group).astype(float)
        self.y_means = np.bincount(group, weights=y) / counts
        self.x_means = np.column_stack(
            [np.bincount(group, weights=x[:, column]) / counts for column in range(x.shape[1])]
        )

    def chunks(self, order: np.ndarray | None = None) -> Iterator[tuple]:
        """The rows, the centred outcomes and the centred design of each chunk."""
        for start in range(0, len(self.y), CHUNK):
            rows = (
                np.arange(start, min(start + CHUNK, len(self.y)))
                if order is None
                else order[start : start + CHUNK]
            )
            group = self.group[rows]
            yield (
                rows,
                self.y[rows] - self.y_means[group],
                self.x[rows].astype(np.float64) - self.x_means[group],
            )

    def meat(self, coefficients: np.ndarray, clusters: np.ndarray) -> np.ndarray:
        """The sum over clusters of the outer products of their summed scores."""
        columns = self.x.shape[1]
        total = np.zeros((columns, columns))
        # In order of the clusters, each chunk's sums are final but for the last cluster's.
        order = np.argsort(clusters, kind="stable")
        open_cluster, open_sum = -1, np.zeros(columns)
        for rows, y, x in self.chunks(order):
            scores = x * (y - x @ coefficients)[:, None]
            found, firsts = np.unique(clusters[rows], return_index=True)
            sums = np.add.reduceat(scores, firsts, axis=0)
            if found[0] == open_cluster:
                sums[0] += open_sum
            else:
                total += np.outer(open_sum, open_sum)
            open_cluster, open_sum = found[-1], sums[-1].copy()
            total += sums[:-1].T @ sums[:-1]
        return total + np.outer(open_sum, open_sum)


def fe_ols(
    y: np.ndarray,
    x: np.ndarray,
    names: Sequence[str],
    fixed_effect: np.ndarray,
    clusters: Sequence[np.ndarray],
) -> Fit:
    """OLS of `y` on the columns of `x` with `fixed_effect` absorbed and the covariance clustered
    by each array in `clusters`, combined as Cameron, Gelbach and Miller (2011) do.

    Groups of the fixed effect with a single row carry no variation within and are dropped first.
    A term that varies in no group, or only as others do, has no estimate of its own: the
    least-squares solution of the least norm shares it.
    """
    group = _codes(fixed_effect)
    kept = np.bincount(group)[group] > 1
    within = _Within(np.asarray(y, dtype=np.float64)[kept], x[kept], _codes(group[kept]))
    dimensions = [_codes(np.asarray(cluster)[kept]) for cluster in clusters]
    parameters = x.shape[1]
    crossed, projected = np.zeros((parameters, parameters)), np.zeros(parameters)
    for _, centred_y, centred_x in within.chunks():
        crossed += centred_x.T @ centred_x
        projected += centred_x.T @ centred_y
    # Scaled to unit diagonal, so that terms in different units weigh alike in the inverse.
    scale = np.sqrt(np.diag(crossed))
    scale = np.where(scale > 0, scale, 1.0)
    bread = np.linalg.pinv(
        crossed / np.outer(scale, scale), rcond=COLLINEAR, hermitian=True
    ) / np.outer(scale, scale)
    coefficients = bread @ projected
    observations = len(within.y)
    counts = [int(codes.max()) + 1 for codes in dimensions]
    fewest = min(counts)
    adjustment = fewest / (fewest - 1) * (observations - 1) / (observations - parameters)
    meat = np.zeros((parameters, parameters))
    # Inclusion and exclusion over the dimensions: each single one added, each pair taken away.
    for subset_size in range(1, len(dimensions) + 1):
        sign = (-1) ** (subset_size + 1)
        for chosen in combinations(range(len(dimensions)), subset_size):
            meat += sign * within.meat(
                coefficients, _joint([dimensions[index] for index in chosen])
            )
    covariance = adjustment * bread @ meat @ bread
    # Two-way clustering can leave the matrix not positive semi-definite.
    values, vectors = np.linalg.eigh((covariance + covariance.T) / 2)
    covariance = vectors @ np.diag(np.clip(values, 0, None)) @ vectors.T
    return Fit(list(names), coefficients, covariance, observations, fewest - 1)


def one_sided_p(fit: Fit, term: str, predicted_sign: int) -> float:
    """The p-value of a one-sided test that the term has the predicted sign (+1 or -1)."""
    index = fit.names.index(term)
    return float(stats.t.sf(predicted_sign * fit.t_values[index], fit.df))


def benjamini_hochberg(p_values: Sequence[float]) -> np.ndarray:
    """Adjusted p-values (q-values) of the Benjamini and Hochberg (1995) step-up procedure."""
    p = np.asarray(p_values, dtype=float)
    order = np.argsort(p)
    ranked = p[order] * len(p) / np.arange(1, len(p) + 1)
    adjusted = np.minimum.accumulate(ranked[::-1])[::-1]
    result = np.empty_like(adjusted)
    result[order] = np.clip(adjusted, 0, 1)
    return result


def equivalence_margin(estimates: Sequence[float]) -> float:
    """One tenth of the mean absolute estimate of a role's predicted-nonzero cells (spec 7.1)."""
    return MARGIN_SHARE * float(np.mean(np.abs(estimates)))


def tost_p(fit: Fit, term: str, margin: float) -> float:
    """Two one-sided tests that the term lies within (-margin, margin): the larger p-value."""
    index = fit.names.index(term)
    estimate, error = fit.coefficients[index], fit.standard_errors[index]
    above = stats.t.sf((estimate + margin) / error, fit.df)
    below = stats.t.cdf((estimate - margin) / error, fit.df)
    return float(max(above, below))


def wald_test(fit: Fit, terms: Sequence[str]) -> tuple[float, float]:
    """The F statistic and p-value of the joint hypothesis that every term is zero."""
    indices = [fit.names.index(term) for term in terms]
    estimate = fit.coefficients[indices]
    covariance = fit.covariance[np.ix_(indices, indices)]
    statistic = float(estimate @ np.linalg.pinv(covariance) @ estimate) / len(indices)
    return statistic, float(stats.f.sf(statistic, len(indices), fit.df))


def rewire(links: pl.DataFrame, seed: int, swaps_per_link: int = 10) -> pl.DataFrame:
    """A Rewired placebo of `links` (`link_id`, `link_type`, `a_cik`, `b_cik`): pairs of Links
    of a type exchange their `b` ends, so every firm keeps its number of Links of each type and
    side, Suppliers stay Suppliers and Customers stay Customers, and no Link joins a firm to
    itself or repeats another.
    """
    generator = np.random.default_rng(seed)
    frames = []
    for (link_type,), group in links.partition_by("link_type", as_dict=True).items():
        a = group.get_column("a_cik").to_numpy().copy()
        b = group.get_column("b_cik").to_numpy().copy()
        undirected = link_type == "competition"

        def key(edge: tuple[int, int], undirected: bool = undirected) -> tuple[int, int]:
            return (min(edge), max(edge)) if undirected else edge

        present = {key((int(x), int(y))) for x, y in zip(a, b, strict=True)}
        for _ in range(swaps_per_link * len(a)):
            first, second = generator.integers(0, len(a), size=2)
            if first == second:
                continue
            new_first, new_second = (int(a[first]), int(b[second])), (int(a[second]), int(b[first]))
            proposals = [new_first, new_second]
            if any(x == y for x, y in proposals):
                continue
            keys = [key(edge) for edge in proposals]
            if any(proposed in present for proposed in keys):
                continue
            present.discard(key((int(a[first]), int(b[first]))))
            present.discard(key((int(a[second]), int(b[second]))))
            present.update(keys)
            b[first], b[second] = b[second], b[first]
        frames.append(group.with_columns(pl.Series("b_cik", b, dtype=pl.Int64)))
    return pl.concat(frames) if frames else links


def pseudo_events(
    events: pl.DataFrame, sessions: pl.DataFrame, seed: int, separation: int = 10
) -> pl.DataFrame:
    """Each Event moved to a random session of its year at least `separation` sessions from any
    of its Source's Events, keeping its window's length (`event_id`, `cik`, `day0`,
    `window_end`)."""
    generator = np.random.default_rng(seed)
    days = sessions.get_column("session").sort().to_list()
    ordinal = {day: index for index, day in enumerate(days)}
    taken: dict[int, set[int]] = {}
    for cik, day0, window_end in events.select("cik", "day0", "window_end").iter_rows():
        start, end = ordinal[day0], ordinal[window_end]
        taken.setdefault(cik, set()).update(range(start - separation, end + separation + 1))
    rows = []
    for event_id, cik, day0, window_end in events.select(
        "event_id", "cik", "day0", "window_end"
    ).iter_rows():
        length = ordinal[window_end] - ordinal[day0]
        year = [
            index
            for index, day in enumerate(days)
            if day.year == day0.year
            and index + length < len(days)
            and not taken[cik].intersection(range(index, index + length + 1))
        ]
        if not year:
            continue
        chosen = int(generator.choice(year))
        rows.append(
            {
                "event_id": event_id,
                "cik": cik,
                "day0": days[chosen],
                "window_end": days[chosen + length],
            }
        )
    return pl.DataFrame(
        rows,
        schema={
            "event_id": pl.String(),
            "cik": pl.Int64(),
            "day0": pl.Date(),
            "window_end": pl.Date(),
        },
    )
