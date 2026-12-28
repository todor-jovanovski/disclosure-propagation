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

Every other forecaster is an ablation of the main one or a baseline (spec 11.3), which H4b compares
it with: the same model without the Shock statements, with FinBERT's tone in their place, or with
the baseline networks in place of the extracted one, each on the same budget; the linear twin on
the theory's interactions, whose twelve trials are ridge penalties; the average Transfer to the
Target's industry; and, once the Source's reaction is known, that reaction times the two firms'
return correlation. The forecasters fall into two suites, each compared and reported on its own.

An autoencoder also depends on the random draws of its training, which no test of the forecasts
sees. So the primary task is forecast again with four other seeds and the settings already chosen,
to show how far the draw alone moves the result.
"""

from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from importlib.metadata import PackageNotFoundError, version
from typing import Any

import numpy as np

from disprop.forecast.autoencoder import Network
from disprop.forecast.models import (
    MAX_ROUNDS,
    PATIENCE,
    BoostedQuantiles,
    LinearQuantiles,
    LocationScale,
    QuantileModel,
)
from disprop.forecast.readings import (
    BASELINE_NETWORKS,
    CORRELATION_NETWORK,
    EVERYTHING,
    INDUSTRY_NETWORK,
    INDUSTRY_TRANSFER,
    NO_STATEMENTS,
    SENTIMENT_ONLY,
    SIMILARITY_NETWORK,
    SOURCE_CORRELATION,
    THEORY,
    Reading,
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
from disprop.forecast.tasks import PRIMARY, ForecastTask, Moment

LEARNING_RATE = 0.05
LEAVES = (7, 31)
FEATURE_SHARES = (0.5, 1.0)
SMALLEST_LEAVES = (200, 1_000, 5_000)
LATENT_SIZES = (8, 16, 32, 64)
# The linear twin's twelve ridge penalties, on columns of unit variance.
PENALTIES = tuple(float(f"{penalty:.2g}") for penalty in np.logspace(-5, 0.5, 12))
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
    # The columns it reads of the rows.
    reading: Reading = EVERYTHING
    # The tasks it can forecast.
    forecasts: Callable[[ForecastTask], bool] = lambda task: True

    def configuration(self) -> dict[str, object]:
        """What decides its forecasts besides the rows, for fingerprints."""
        return {
            "trials": [
                {"representation": dict(trial.representation), "model": dict(trial.model)}
                for trial in self.trials
            ],
            "rounds": [MAX_ROUNDS, PATIENCE],
            "representation": dict(self.fixed),
            "reading": [self.reading.name, self.reading.version],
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
        forecasts=lambda task: task == PRIMARY,
    )
    for seed in OTHER_SEEDS
)


def _knows_content(task: ForecastTask) -> bool:
    return task.moment is not Moment.PRE_EVENT


def _of_targets(task: ForecastTask) -> bool:
    return task.firm == "target"


def _ablation(
    name: str, title: str, reading: Reading, forecasts: Callable[[ForecastTask], bool]
) -> Forecaster:
    """The main forecaster on other columns, with the same budget."""
    return replace(FEATURES, name=name, title=title, reading=reading, forecasts=forecasts)


def _baseline(
    name: str, title: str, reading: Reading, forecasts: Callable[[ForecastTask], bool]
) -> Forecaster:
    """A location in units of volatility, with its training residuals' quantiles."""
    return Forecaster(
        name=name,
        title=title,
        represent=lambda settings: Unchanged(),
        model=partial(LocationScale, location=0),
        trials=(Trial(),),
        reading=reading,
        forecasts=forecasts,
    )


LINEAR = Forecaster(
    name="linear",
    title="Linear twin on the theory's interactions",
    represent=lambda settings: Unchanged(),
    model=LinearQuantiles,
    trials=tuple(Trial(model={"penalty": penalty}) for penalty in PENALTIES),
    libraries=("scipy",),
    reading=THEORY,
)
CONTENT_ABLATIONS = (
    _ablation("no_statements", "Without Shock statements", NO_STATEMENTS, _knows_content),
    _ablation("sentiment", "FinBERT tone for Shock statements", SENTIMENT_ONLY, _knows_content),
)
NETWORK_ABLATIONS = (
    _ablation("industry_network", "Industry codes for Links", INDUSTRY_NETWORK, _of_targets),
    _ablation(
        "similarity_network", "Product similarity for Links", SIMILARITY_NETWORK, _of_targets
    ),
    _ablation(
        "correlation_network", "Return correlation for Links", CORRELATION_NETWORK, _of_targets
    ),
    _ablation(
        "baseline_networks", "All three baseline networks for Links", BASELINE_NETWORKS, _of_targets
    ),
)
BASELINES = (
    _baseline(
        "industry_transfer",
        "Average Transfer to the Target's industry",
        INDUSTRY_TRANSFER,
        lambda task: task.outcome == "transfer",
    ),
    _baseline(
        "source_correlation",
        "Source reaction times return correlation",
        SOURCE_CORRELATION,
        lambda task: task.moment is Moment.POST_REACTION,
    ),
)

# The two comparisons, each of its forecasters against LightGBM on the features: of Feature
# representations (H4d), and of content, networks and simpler models (H4b).
REPRESENTATIONS = "representations"
ABLATIONS = "ablations"
SUITES: dict[str, tuple[str, ...]] = {
    REPRESENTATIONS: tuple(one.name for one in (FEATURES, AUTOENCODER, PCA, VOLATILITY, *RESEEDED)),
    ABLATIONS: tuple(
        one.name
        for one in (
            FEATURES,
            LINEAR,
            *CONTENT_ABLATIONS,
            *NETWORK_ABLATIONS,
            VOLATILITY,
            *BASELINES,
        )
    ),
}

FORECASTERS: dict[str, Forecaster] = {
    forecaster.name: forecaster
    for forecaster in (
        FEATURES,
        AUTOENCODER,
        PCA,
        VOLATILITY,
        *RESEEDED,
        LINEAR,
        *CONTENT_ABLATIONS,
        *NETWORK_ABLATIONS,
        *BASELINES,
    )
}


def forecasters_of(task: ForecastTask, suite: str | None = None) -> list[Forecaster]:
    """Who forecasts a task, in one suite or in both."""
    return [
        forecaster
        for forecaster in FORECASTERS.values()
        if forecaster.forecasts(task) and (suite is None or forecaster.name in SUITES[suite])
    ]
