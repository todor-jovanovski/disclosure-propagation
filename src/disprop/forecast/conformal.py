"""Calibrated Impact ranges (spec 12, ADR-0014).

Quantile forecasts are first rearranged so they never cross (Chernozhukov, Fernandez-Val and
Galichon 2010). A central range then comes from conformalized quantile regression (Romano,
Patterson and Candes 2019): the conformity score of a resolved forecast is how far its outcome
fell outside the range, and the range widens by the score's quantile over the calibration window,
separately per Calibration group (Mondrian), a group with too few scores taking the pooled one.
Online, the miscoverage level of each group adapts by dynamically tuned adaptive conformal
inference (Gibbs and Candes 2024, Algorithm 2): experts with step sizes from 0.001 to 0.128,
weighted by their recent pinball loss with the paper's settings for intervals of 500 forecasts.
"""

import math
from collections.abc import Hashable, Sequence
from dataclasses import dataclass, field

import numpy as np

STEP_SIZES = (0.001, 0.002, 0.004, 0.008, 0.016, 0.032, 0.064, 0.128)
# The interval length the weights and mixing are set for (spec 21).
INTERVAL = 500
# A group with fewer calibration scores takes the pooled correction.
MIN_GROUP_SCORES = 50


def rearrange(quantiles: np.ndarray) -> np.ndarray:
    """Each row's quantiles sorted, which removes crossings without moving a correct order."""
    return np.sort(quantiles, axis=1)


def conformity_scores(y: np.ndarray, lower: np.ndarray, upper: np.ndarray) -> np.ndarray:
    """How far each outcome fell outside its range; negative inside it."""
    return np.maximum(lower - y, y - upper)


def correction(scores: np.ndarray, alpha: float) -> float:
    """The widening that covers a share 1 - alpha of new outcomes, from scores in ascending order:
    the ceil((1 - alpha)(n + 1))-th smallest, infinite when that exceeds n, and negative infinity
    for alpha of 1 or more."""
    return float(_corrections(_bounded(scores), np.array([alpha]))[0])


def _bounded(scores: np.ndarray) -> np.ndarray:
    """Ascending scores between minus and plus infinity, so that a score's rank is its place."""
    return np.concatenate([[-np.inf], scores, [np.inf]])


def _corrections(bounded: np.ndarray, alphas: np.ndarray) -> np.ndarray:
    ranks = np.ceil((1 - np.maximum(alphas, 0.0)) * (len(bounded) - 1))
    return bounded[np.clip(ranks, 0, len(bounded) - 1).astype(np.int64)]


@dataclass
class MondrianCalibration:
    """Calibration scores per group, ascending, with the pooled ones for groups that have too
    few."""

    scores: dict[Hashable, np.ndarray]
    pooled: np.ndarray

    @classmethod
    def fit(
        cls, scores: np.ndarray, groups: Sequence[Hashable], minimum: int = MIN_GROUP_SCORES
    ) -> "MondrianCalibration":
        by_group: dict[Hashable, list[float]] = {}
        for score, group in zip(scores, groups, strict=True):
            by_group.setdefault(group, []).append(float(score))
        kept = {
            group: np.sort(np.asarray(values))
            for group, values in by_group.items()
            if len(values) >= minimum
        }
        return cls(kept, np.sort(np.asarray(scores, dtype=float)))

    def of(self, group: Hashable) -> np.ndarray:
        return self.scores.get(group, self.pooled)


def largest_covering_alpha(score: float, calibration: np.ndarray) -> float:
    """The largest miscoverage level whose range still holds the outcome: 1 - r/(n + 1), with r
    the number of calibration scores below the outcome's score."""
    below = int(np.searchsorted(calibration, score, side="left"))
    return 1 - below / (len(calibration) + 1)


def _pinball(beta: float, theta: np.ndarray, alpha: float) -> np.ndarray:
    return alpha * (beta - theta) - np.minimum(0.0, beta - theta)


@dataclass
class AdaptiveLevel:
    """One Calibration group's miscoverage level, adapted online (DtACI, Algorithm 2) against its
    calibration scores."""

    alpha: float
    # The group's calibration scores, ascending.
    calibration: np.ndarray
    step_sizes: Sequence[float] = STEP_SIZES
    interval: int = INTERVAL
    levels: np.ndarray = field(init=False)
    weights: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.levels = np.full(len(self.step_sizes), self.alpha)
        self.weights = np.ones(len(self.step_sizes))
        self._steps = np.asarray(self.step_sizes)
        self._bounded = _bounded(self.calibration)
        spread = (1 - self.alpha) ** 2 * self.alpha**2
        self._learning_rate = math.sqrt(3 / self.interval) * math.sqrt(
            (math.log(len(self.step_sizes) * self.interval) + 2) / spread
        )

    @property
    def mixing(self) -> float:
        return 1 / (2 * self.interval)

    def current(self) -> float:
        """The level to use for the next forecast: the experts' levels, weighted."""
        return float(self.weights @ self.levels / self.weights.sum())

    def widening(self) -> float:
        """How much the next range widens at the current level. A level so low that no score
        reaches it would widen without bound; it takes the largest score, and the experts go on
        as if it had been unbounded, so they recover as they would."""
        widest = _corrections(self._bounded, np.array([self.current()]))[0]
        return float(np.clip(widest, self.calibration[0], self.calibration[-1]))

    def update(self, score: float) -> None:
        """Learn from a resolved forecast's conformity score."""
        beta = largest_covering_alpha(score, self.calibration)
        losses = _pinball(beta, self.levels, self.alpha)
        weighted = self.weights * np.exp(-self._learning_rate * losses)
        total = weighted.sum()
        weights = (1 - self.mixing) * weighted + total * self.mixing / len(weighted)
        # Rescaled for numerical range; only ratios matter.
        self.weights = weights / weights.sum()
        missed = score > _corrections(self._bounded, self.levels)
        self.levels = self.levels + self._steps * (self.alpha - missed)


def adaptive_widening(
    scores: np.ndarray,
    groups: Sequence[Hashable],
    made: np.ndarray,
    resolved: np.ndarray,
    calibration: MondrianCalibration,
    alpha: float,
) -> np.ndarray:
    """How much each forecast's range widens, its group's level adapting through the year.

    The forecasts come in order of the session they are made for (`made`, session ordinals), and a
    group learns from one's conformity score only once its outcome has resolved in an earlier
    session (`resolved`), in the order the outcomes resolve.
    """
    widening = np.empty(len(scores))
    members: dict[Hashable, list[int]] = {}
    for position, group in enumerate(groups):
        members.setdefault(group, []).append(position)
    for group, positions in members.items():
        rows = np.asarray(positions)
        level = AdaptiveLevel(alpha, calibration.of(group))
        learning = rows[np.argsort(resolved[rows], kind="stable")]
        resolving = resolved[learning]
        learnt = 0
        sessions, starts = np.unique(made[rows], return_index=True)
        for session, start, stop in zip(sessions, starts, [*starts[1:], len(rows)], strict=True):
            known = int(np.searchsorted(resolving, session, side="left"))
            for row in learning[learnt:known]:
                level.update(float(scores[row]))
            learnt = known
            widening[rows[start:stop]] = level.widening()
    return widening
