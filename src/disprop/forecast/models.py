"""Quantile models behind one interface (spec 11.3, 14.1).

The main model is gradient-boosted quantile regression with LightGBM, one booster per level with
the pinball loss; its linear twin is quantile regression on the firms' state and the theory's
interactions (`readings`); and the baselines forecast a location with the quantiles
of the training residuals around it, scaled by a column of each row when they have one.

What a model leaves open until it sees later rows, such as when boosting stops, it settles on a
held-out year and hands on as parameters, so the fit on all the training rows repeats it.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

LEVELS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)
# The most boosting rounds, and the rounds without a lower loss after which boosting stops.
MAX_ROUNDS = 1_000
PATIENCE = 50
# The linear model holds its scaled columns within this many standard deviations.
MAX_DEVIATIONS = 5.0


class QuantileModel(Protocol):
    """Fits on features and outcomes, then forecasts one column of quantiles per level."""

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "QuantileModel": ...

    def settle(
        self,
        features: np.ndarray,
        outcomes: np.ndarray,
        held_features: np.ndarray,
        held_outcomes: np.ndarray,
    ) -> Mapping[str, Any]:
        """Fit, settling on held-out rows what the parameters leave open, and return it as the
        parameters of a later fit."""
        ...

    def predict(self, features: np.ndarray) -> np.ndarray: ...


@dataclass
class BoostedQuantiles:
    """LightGBM with the pinball loss, one booster per level.

    Equal parameters, rows and seed give equal boosters whatever the number of threads
    (`deterministic` with column-wise histograms).
    """

    levels: Sequence[float] = LEVELS
    params: Mapping[str, Any] = field(default_factory=dict)
    # Boosting rounds: one number for every level, or one per level.
    rounds: int | Sequence[int] = MAX_ROUNDS
    seed: int = 0
    boosters: list[Any] = field(default_factory=list, init=False, repr=False)

    def _params(self, **more: Any) -> dict[str, Any]:
        return {
            "objective": "quantile",
            "metric": "quantile",
            "seed": self.seed,
            "deterministic": True,
            "force_col_wise": True,
            "verbose": -1,
            **self.params,
            **more,
        }

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "BoostedQuantiles":
        import lightgbm

        data = lightgbm.Dataset(features, outcomes, params=self._params())
        rounds = [self.rounds] * len(self.levels) if isinstance(self.rounds, int) else self.rounds
        self.boosters = [
            lightgbm.train(self._params(alpha=level), data, num_boost_round=count)
            for level, count in zip(self.levels, rounds, strict=True)
        ]
        return self

    def settle(
        self,
        features: np.ndarray,
        outcomes: np.ndarray,
        held_features: np.ndarray,
        held_outcomes: np.ndarray,
    ) -> Mapping[str, Any]:
        """Stop each level's boosting where its loss on the held-out rows is lowest."""
        import lightgbm

        data = lightgbm.Dataset(features, outcomes, params=self._params())
        held = lightgbm.Dataset(held_features, held_outcomes, reference=data)
        most = self.rounds if isinstance(self.rounds, int) else max(self.rounds)
        self.boosters = [
            lightgbm.train(
                self._params(alpha=level),
                data,
                num_boost_round=most,
                valid_sets=[held],
                callbacks=[lightgbm.early_stopping(PATIENCE, verbose=False)],
            )
            for level in self.levels
        ]
        return {"rounds": [booster.best_iteration for booster in self.boosters]}

    def predict(self, features: np.ndarray) -> np.ndarray:
        return np.column_stack([booster.predict(features) for booster in self.boosters])


@dataclass
class LinearQuantiles:
    """Linear quantile regression with an intercept and a ridge penalty, one fit per level.

    The pinball loss is smoothed by a Gaussian kernel (Fernandes, Guerre and Horta 2021; He et al.
    2023), which makes it differentiable, so a quasi-Newton method fits hundreds of thousands of
    rows in seconds where linear programming takes hours, at a bias that shrinks with the rows. The
    columns are scaled to unit variance and held within five standard deviations, a missing value
    counts as the column's mean, and at most `rows` rows drawn with the seed are fitted.
    """

    levels: Sequence[float] = LEVELS
    # The ridge penalty on each scaled column's coefficient; the intercept carries none.
    penalty: float = 0.0
    rows: int = 300_000
    seed: int = 0
    _center: np.ndarray = field(init=False, repr=False)
    _spread: np.ndarray = field(init=False, repr=False)
    coefficients: list[np.ndarray] = field(default_factory=list, init=False, repr=False)

    def _design(self, features: np.ndarray) -> np.ndarray:
        scaled = (features - self._center) / self._spread
        np.clip(np.nan_to_num(scaled, copy=False), -MAX_DEVIATIONS, MAX_DEVIATIONS, out=scaled)
        return np.column_stack([np.ones(len(scaled)), scaled])

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "LinearQuantiles":
        if len(features) > self.rows:
            drawn = np.random.default_rng(self.seed).choice(len(features), self.rows, replace=False)
            features, outcomes = features[np.sort(drawn)], outcomes[np.sort(drawn)]
        wide = features.astype(np.float64)
        known = ~np.isnan(wide)
        counts = np.maximum(known.sum(axis=0), 1)
        self._center = np.where(known, wide, 0.0).sum(axis=0) / counts
        deviations = np.where(known, wide - self._center, 0.0)
        spread = np.sqrt((deviations**2).sum(axis=0) / counts)
        self._spread = np.where(spread > 0, spread, 1.0)
        design = self._design(wide)
        start = np.zeros(design.shape[1])
        self.coefficients = []
        for level in self.levels:
            start = start.copy()
            start[0] = np.quantile(outcomes, level)
            start = _smoothed_fit(design, outcomes, level, self.penalty, start)
            self.coefficients.append(start)
        return self

    def settle(
        self,
        features: np.ndarray,
        outcomes: np.ndarray,
        held_features: np.ndarray,
        held_outcomes: np.ndarray,
    ) -> Mapping[str, Any]:
        self.fit(features, outcomes)
        return {}

    def predict(self, features: np.ndarray) -> np.ndarray:
        design = self._design(features.astype(np.float64))
        return np.column_stack([design @ coefficients for coefficients in self.coefficients])


def _smoothed_fit(
    design: np.ndarray, outcomes: np.ndarray, level: float, penalty: float, start: np.ndarray
) -> np.ndarray:
    """The coefficients of least smoothed pinball loss, from `start`."""
    from scipy.optimize import minimize
    from scipy.special import ndtr

    total, columns = design.shape
    scale = float(np.quantile(np.abs(outcomes - np.median(outcomes)), 0.75)) or 1.0
    # The bandwidth of He et al. (2023, section 5.1), in units of the outcomes' spread.
    rate = ((columns + np.log(total)) / total) ** 0.4
    bandwidth = scale * max(0.05, float(np.sqrt(level * (1 - level)) * rate))
    ridge = np.full(columns, penalty)
    ridge[0] = 0.0

    def loss(coefficients: np.ndarray) -> tuple[float, np.ndarray]:
        error = outcomes - design @ coefficients
        ratio = error / bandwidth
        below = ndtr(-ratio)
        smoothed = error * (level - below) + bandwidth * np.exp(-(ratio**2) / 2) / np.sqrt(
            2 * np.pi
        )
        value = smoothed.mean() + 0.5 * float(ridge @ coefficients**2)
        return float(value), -design.T @ (level - below) / total + ridge * coefficients

    return minimize(loss, start, jac=True, method="L-BFGS-B", options={"maxiter": 500}).x


@dataclass
class LocationScale:
    """A baseline: a location forecast from one feature column (none for zero), with the training
    residuals' quantiles, each residual divided by a scale column when one is given and multiplied
    back by the forecast row's."""

    location: int | None = None
    scale: int | None = None
    levels: Sequence[float] = LEVELS
    residual_quantiles: np.ndarray = field(
        default_factory=lambda: np.zeros(0), init=False, repr=False
    )

    def _location(self, features: np.ndarray) -> np.ndarray:
        if self.location is None:
            return np.zeros(len(features))
        return features[:, self.location]

    def _scale(self, features: np.ndarray) -> np.ndarray:
        if self.scale is None:
            return np.ones(len(features))
        return features[:, self.scale]

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "LocationScale":
        residuals = (outcomes - self._location(features)) / self._scale(features)
        valid = np.isfinite(residuals)
        self.residual_quantiles = np.quantile(residuals[valid], self.levels)
        return self

    def settle(
        self,
        features: np.ndarray,
        outcomes: np.ndarray,
        held_features: np.ndarray,
        held_outcomes: np.ndarray,
    ) -> Mapping[str, Any]:
        self.fit(features, outcomes)
        return {}

    def predict(self, features: np.ndarray) -> np.ndarray:
        return (
            self._location(features)[:, None]
            + self._scale(features)[:, None] * self.residual_quantiles[None, :]
        )
