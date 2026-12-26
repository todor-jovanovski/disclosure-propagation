"""The registry of forecasters: what each reads, its model, and the settings tuning may choose.

A forecaster joins a Feature representation to a quantile model. LightGBM reads the features
themselves, an autoencoder's latent values, or as many principal components, and is otherwise the
same, so a difference between their losses comes from what they read (ADR-0027). Every forecaster
forecasts in units of the firm's own volatility (`walkforward`), so the volatility baseline, the
same quantiles for every firm in those units, is what LightGBM forecasts before its first tree and
shows what any learning adds.

Every LightGBM forecaster gets the same budget of twelve tuning trials, over the same twelve
settings in the same order. A compressed one's trials also draw the number of latent values, a
quarter of them each size, spread so that each size meets every leaf size. The settings are small
trees with large leaves, since daily abnormal returns are mostly noise and one Event's forecasts
move together.

An autoencoder also depends on the random draws of its training, which no test of the forecasts
sees. So the primary task is forecast again with four other seeds and the settings already chosen,
to show how far the draw alone moves the result.
"""

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from typing import Any

from disprop.forecast.autoencoder import Network
from disprop.forecast.models import (
    MAX_ROUNDS,
    PATIENCE,
    BoostedQuantiles,
    LocationScale,
    QuantileModel,
)
from disprop.forecast.representations import (
    KNOTS,
    MAX_ROWS,
    MAX_SCORE,
    Autoencoder,
    PrincipalComponents,
    Representation,
    Unchanged,
)
from disprop.forecast.tasks import PRIMARY, ForecastTask

LEARNING_RATE = 0.05
LEAVES = (7, 31)
FEATURE_SHARES = (0.5, 1.0)
SMALLEST_LEAVES = (200, 1_000, 5_000)
LATENT_SIZES = (8, 16, 32, 64)
# The seeds the primary task is forecast again with, beside the autoencoder's own 0.
OTHER_SEEDS = (1, 2, 3, 4)

LIGHTGBM_SETTINGS: tuple[dict[str, Any], ...] = tuple(
    {
        "learning_rate": LEARNING_RATE,
        "num_leaves": leaves,
        "feature_fraction": share,
        "min_data_in_leaf": smallest,
    }
    for leaves in LEAVES
    for share in FEATURE_SHARES
    for smallest in SMALLEST_LEAVES
)


@dataclass(frozen=True)
class Trial:
    """One draw of the tuning budget: the representation's settings and the model's."""

    representation: Mapping[str, Any] = field(default_factory=dict)
    model: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Forecaster:
    name: str
    # How a report names it.
    title: str
    # Builds the representation from a trial's settings.
    represent: Callable[[Mapping[str, Any]], Representation]
    model: Callable[..., QuantileModel]
    trials: tuple[Trial, ...]
    # What its representation has in common over all trials.
    fixed: Mapping[str, object] = field(default_factory=dict)
    # The libraries whose versions change its forecasts.
    libraries: tuple[str, ...] = ()
    # The forecaster whose chosen trial it takes over instead of tuning its own.
    follows: str | None = None

    def configuration(self) -> dict[str, object]:
        """What decides its forecasts besides the rows, for fingerprints."""
        return {
            "trials": [
                {"representation": dict(trial.representation), "model": dict(trial.model)}
                for trial in self.trials
            ],
            "rounds": [MAX_ROUNDS, PATIENCE],
            "representation": dict(self.fixed),
            "libraries": {library: _version(library) for library in self.libraries},
        }


def _version(library: str) -> str:
    try:
        return version(library)
    except PackageNotFoundError as error:
        raise RuntimeError(f"{library} is not installed: uv sync --extra autoencoder") from error


def _latent_size(trial: int) -> int:
    block, position = divmod(trial, len(SMALLEST_LEAVES))
    return LATENT_SIZES[(block + position) % len(LATENT_SIZES)]


_FEATURE_TRIALS = tuple(Trial(model={"params": params}) for params in LIGHTGBM_SETTINGS)
_LATENT_TRIALS = tuple(
    Trial({"size": _latent_size(number)}, {"params": params})
    for number, params in enumerate(LIGHTGBM_SETTINGS)
)


_SCALE = {"rows": MAX_ROWS, "knots": KNOTS, "largest": MAX_SCORE}


def _autoencoder(settings: Mapping[str, Any], *, seed: int = 0) -> Representation:
    network = Network(**settings.get("network", {}))
    return Autoencoder(settings["size"], seed=seed, network=network)


FEATURES = Forecaster(
    name="features",
    title="LightGBM on the features",
    represent=lambda settings: Unchanged(),
    model=BoostedQuantiles,
    trials=_FEATURE_TRIALS,
    libraries=("lightgbm",),
)
AUTOENCODER = Forecaster(
    name="autoencoder",
    title="LightGBM on the autoencoder's latent values",
    represent=_autoencoder,
    model=BoostedQuantiles,
    trials=_LATENT_TRIALS,
    fixed={**_SCALE, "network": asdict(Network())},
    libraries=("lightgbm", "torch"),
)
PCA = Forecaster(
    name="pca",
    title="LightGBM on principal components",
    represent=lambda settings: PrincipalComponents(settings["size"]),
    model=BoostedQuantiles,
    trials=_LATENT_TRIALS,
    fixed=_SCALE,
    libraries=("lightgbm",),
)
VOLATILITY = Forecaster(
    name="volatility",
    title="The firm's volatility alone, without learning",
    represent=lambda settings: Unchanged(),
    model=LocationScale,
    trials=(Trial(),),
)

RESEEDED = tuple(
    replace(
        AUTOENCODER,
        name=f"autoencoder_seed_{seed}",
        title=f"{AUTOENCODER.title}, seed {seed}",
        represent=partial(_autoencoder, seed=seed),
        fixed={**AUTOENCODER.fixed, "seed": seed},
        follows=AUTOENCODER.name,
    )
    for seed in OTHER_SEEDS
)

FORECASTERS: dict[str, Forecaster] = {
    forecaster.name: forecaster
    for forecaster in (FEATURES, AUTOENCODER, PCA, VOLATILITY, *RESEEDED)
}


def forecasters_of(task: ForecastTask) -> list[Forecaster]:
    """Who forecasts a task: everyone but the other seeds, which forecast the primary one only."""
    return [
        forecaster
        for forecaster in FORECASTERS.values()
        if forecaster.follows is None or task == PRIMARY
    ]
