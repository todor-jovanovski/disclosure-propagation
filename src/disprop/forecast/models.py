"""Quantile models behind one interface, in one registry (spec 11.3, 14.1).

The main model is gradient-boosted quantile regression with LightGBM, one booster per level with
the pinball loss; its linear twin is quantile regression on the same features, which the analysis
restricts to the theory's interactions; and the baselines forecast a location with the quantiles
of the training residuals around it, scaled by each row's volatility when they have one.
"""

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import numpy as np

LEVELS = (0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95)


class QuantileModel(Protocol):
    """Fits on features and outcomes, then forecasts one column of quantiles per level."""

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "QuantileModel": ...

    def predict(self, features: np.ndarray) -> np.ndarray: ...


@dataclass
class BoostedQuantiles:
    """LightGBM with the pinball loss, one booster per level."""

    levels: Sequence[float] = LEVELS
    params: Mapping[str, Any] = field(default_factory=dict)
    rounds: int = 500
    seed: int = 0
    boosters: list[Any] = field(default_factory=list, init=False)

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "BoostedQuantiles":
        import lightgbm

        self.boosters = [
            lightgbm.train(
                {
                    "objective": "quantile",
                    "alpha": level,
                    "seed": self.seed,
                    "deterministic": True,
                    "num_threads": 1,
                    "verbose": -1,
                    **self.params,
                },
                lightgbm.Dataset(features, outcomes),
                num_boost_round=self.rounds,
            )
            for level in self.levels
        ]
        return self

    def predict(self, features: np.ndarray) -> np.ndarray:
        return np.column_stack([booster.predict(features) for booster in self.boosters])


@dataclass
class LinearQuantiles:
    """Linear quantile regression with an intercept, one fit per level (Koenker and Bassett)."""

    levels: Sequence[float] = LEVELS
    coefficients: list[np.ndarray] = field(default_factory=list, init=False)

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "LinearQuantiles":
        from statsmodels.regression.quantile_regression import QuantReg

        design = np.column_stack([np.ones(len(features)), features])
        self.coefficients = [
            np.asarray(QuantReg(outcomes, design).fit(q=level, max_iter=5000).params)
            for level in self.levels
        ]
        return self

    def predict(self, features: np.ndarray) -> np.ndarray:
        design = np.column_stack([np.ones(len(features)), features])
        return np.column_stack([design @ coefficients for coefficients in self.coefficients])


@dataclass
class LocationScale:
    """A baseline: a location forecast from one feature column (none for zero), with the training
    residuals' quantiles, each residual divided by a scale column when one is given (a row's
    volatility) and multiplied back by the forecast row's."""

    location: int | None = None
    scale: int | None = None
    levels: Sequence[float] = LEVELS
    residual_quantiles: np.ndarray = field(default_factory=lambda: np.zeros(0), init=False)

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

    def predict(self, features: np.ndarray) -> np.ndarray:
        return (
            self._location(features)[:, None]
            + self._scale(features)[:, None] * self.residual_quantiles[None, :]
        )


# Every model the walk-forward evaluation can run, by name; each builds a fresh model from the
# columns of its feature matrix it needs.
REGISTRY: dict[str, Callable[..., QuantileModel]] = {
    "boosted": BoostedQuantiles,
    "linear": LinearQuantiles,
    "location_scale": LocationScale,
}
