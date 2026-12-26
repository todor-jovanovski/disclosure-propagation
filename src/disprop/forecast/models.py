"""Quantile models behind one interface (spec 11.3, 14.1).

The main model is gradient-boosted quantile regression with LightGBM, one booster per level with
the pinball loss; its linear twin is quantile regression on the same features, which the analysis
restricts to the theory's interactions; and the baselines forecast a location with the quantiles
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
    """Linear quantile regression with an intercept, one fit per level (Koenker and Bassett)."""

    levels: Sequence[float] = LEVELS
    coefficients: list[np.ndarray] = field(default_factory=list, init=False, repr=False)

    def fit(self, features: np.ndarray, outcomes: np.ndarray) -> "LinearQuantiles":
        from statsmodels.regression.quantile_regression import QuantReg

        design = np.column_stack([np.ones(len(features)), features])
        self.coefficients = [
            np.asarray(QuantReg(outcomes, design).fit(q=level, max_iter=5000).params)
            for level in self.levels
        ]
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
        design = np.column_stack([np.ones(len(features)), features])
        return np.column_stack([design @ coefficients for coefficients in self.coefficients])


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
