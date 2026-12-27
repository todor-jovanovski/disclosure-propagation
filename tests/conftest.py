from pathlib import Path

import pytest

from disprop.pipeline import Runner
from tests import forecast_store


@pytest.fixture(scope="session")
def forecast_runner(tmp_path_factory: pytest.TempPathFactory) -> Runner:
    """The Predictive track's synthetic store with its feature tables that hold no outcome."""
    root: Path = tmp_path_factory.mktemp("forecast")
    runner = forecast_store.build(root)
    runner.run("event_content")
    runner.run("event_tone")
    runner.run("pair_features")
    return runner


@pytest.fixture(scope="module")
def own_forecast_runner(
    forecast_runner: Runner, tmp_path_factory: pytest.TempPathFactory
) -> Runner:
    """A copy of that store for a module whose tests write to it, which the others must not see."""
    return forecast_store.copied(forecast_runner, tmp_path_factory.mktemp("own_forecast"))
