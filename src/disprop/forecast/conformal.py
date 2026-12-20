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
    """The widening that covers a share 1 - alpha of new outcomes: the ceil((1 - alpha)(n + 1))-th
    smallest score, infinite when that exceeds n, and negative infinity for alpha of 1 or more."""
    if alpha >= 1:
        return -math.inf
    rank = math.ceil((1 - max(alpha, 0.0)) * (len(scores) + 1))
    if rank > len(scores):
        return math.inf
    return float(np.sort(scores)[rank - 1])


@dataclass
class MondrianCalibration:
    """Calibration scores per group, with the pooled scores for groups that have too few."""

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
    """One Calibration group's miscoverage level, adapted online (DtACI, Algorithm 2)."""

    alpha: float
    step_sizes: Sequence[float] = STEP_SIZES
    interval: int = INTERVAL
    levels: np.ndarray = field(init=False)
    weights: np.ndarray = field(init=False)

    def __post_init__(self) -> None:
        self.levels = np.full(len(self.step_sizes), self.alpha)
        self.weights = np.ones(len(self.step_sizes))

    @property
    def mixing(self) -> float:
        return 1 / (2 * self.interval)

    @property
    def learning_rate(self) -> float:
        experts = len(self.step_sizes)
        spread = (1 - self.alpha) ** 2 * self.alpha**2
        return math.sqrt(3 / self.interval) * math.sqrt(
            (math.log(experts * self.interval) + 2) / spread
        )

    def current(self) -> float:
        """The level to use for the next forecast: the experts' levels, weighted."""
        return float(self.weights @ self.levels / self.weights.sum())

    def update(self, score: float, calibration: np.ndarray) -> None:
        """Learn from a resolved forecast's conformity score."""
        beta = largest_covering_alpha(score, calibration)
        losses = _pinball(beta, self.levels, self.alpha)
        weighted = self.weights * np.exp(-self.learning_rate * losses)
        total = weighted.sum()
        self.weights = (1 - self.mixing) * weighted + total * self.mixing / len(self.weights)
        # Rescaled for numerical range; only ratios matter.
        self.weights /= self.weights.sum()
        corrections = np.array([correction(calibration, level) for level in self.levels])
        missed = (score > corrections).astype(float)
        self.levels = self.levels + np.asarray(self.step_sizes) * (self.alpha - missed)
