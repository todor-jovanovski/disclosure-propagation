import inspect
from importlib.util import find_spec

import numpy as np
import pytest

from disprop.forecast import representations
from disprop.forecast.autoencoder import Network, run, train_apart
from disprop.forecast.forecasters import FORECASTERS, LATENT_SIZES, SMALLEST_LEAVES
from disprop.forecast.representations import (
    MAX_SCORE,
    Autoencoder,
    NormalScores,
    PrincipalComponents,
    Unchanged,
)

# Looked for without importing it: PyTorch must stay out of the process that runs LightGBM.
needs_torch = pytest.mark.skipif(find_spec("torch") is None, reason="needs PyTorch")


def curved_rows(count: int, seed: int) -> np.ndarray:
    """Twelve columns that two hidden values decide, along curves no straight line follows."""
    rng = np.random.default_rng(seed)
    a, b = rng.uniform(-1, 1, (2, count))
    columns = [np.sin(3 * a), np.cos(3 * a), a**2, np.sin(3 * b), np.cos(3 * b), b**2]
    columns += [a * b, np.abs(a), np.abs(b), a, b, np.sin(2 * (a + b))]
    return np.column_stack(columns).astype(np.float32)


def test_every_column_is_read_as_the_normal_scores_of_its_ranks() -> None:
    rng = np.random.default_rng(1)
    heavy = np.exp(3 * rng.normal(size=20_000))
    rare = (rng.random(20_000) < 0.001).astype(float)
    counts = rng.poisson(1.0, 20_000).astype(float)
    constant = np.full(20_000, 7.0)
    rows = np.column_stack([heavy, rare, constant, counts]).astype(np.float32)

    scale = NormalScores.of(rows)
    scaled = scale.transform(rows)

    # The constant column is left out.
    assert scale.origins == [0, 1, 3]
    assert scaled[:, 0].mean() == pytest.approx(0, abs=0.01)
    assert scaled[:, 0].std() == pytest.approx(1, abs=0.01)
    # The order is kept, whatever the tail.
    assert np.all(np.diff(scaled[np.argsort(heavy), 0]) >= 0)
    assert scaled[:, 2].std() == pytest.approx(1, abs=0.02)
    # A one-in-a-thousand value would lie 30 standard deviations out.
    assert scaled[:, 1].max() == MAX_SCORE


def test_a_missing_value_reads_as_the_mean_with_an_indicator() -> None:
    rows = np.column_stack([np.arange(100.0), np.arange(100.0)]).astype(np.float32)
    rows[:25, 1] = np.nan

    scale = NormalScores.of(rows)
    scaled = scale.transform(rows)

    assert scale.origins == [0, 1, 1]
    assert np.all(scaled[:25, 1] == 0) and scaled[25:, 1].mean() == pytest.approx(0, abs=1e-6)
    assert np.unique(scaled[:25, 2]).size == 1 and scaled[0, 2] > 0 > scaled[99, 2]
    # A column complete when fitted has no indicator, and a later gap in it reads as the mean.
    late = scale.transform(np.array([[np.nan, 50.0]], dtype=np.float32))
    assert late[0, 0] == 0


def test_no_representation_can_be_given_an_outcome() -> None:
    for kind in (Unchanged, PrincipalComponents, Autoencoder):
        assert list(inspect.signature(kind.fit).parameters) == ["self", "features"]
        assert list(inspect.signature(kind.transform).parameters) == ["self", "features"]


def test_principal_components_are_the_directions_of_most_variance() -> None:
    rng = np.random.default_rng(2)
    hidden = rng.normal(size=(5_000, 2))
    rows = (hidden @ rng.normal(size=(2, 8)) + 0.01 * rng.normal(size=(5_000, 8))).astype(
        np.float32
    )
    groups = ["left"] * 4 + ["right"] * 4

    two = PrincipalComponents(size=2).fit(rows)
    one = PrincipalComponents(size=1).fit(rows)

    assert two.transform(rows).shape == (5_000, 2)
    kept = two.variance_kept(rows, groups)
    assert set(kept) == {"all", "left", "right"} and min(kept.values()) > 0.99
    assert one.variance_kept(rows, groups)["all"] < 0.95


def test_a_compression_never_keeps_more_values_than_half_its_columns() -> None:
    rows = np.random.default_rng(3).normal(size=(500, 6)).astype(np.float32)
    assert PrincipalComponents(size=64).fit(rows).transform(rows).shape == (500, 3)


def test_more_rows_than_the_network_needs_are_sampled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(representations, "MAX_ROWS", 100)
    monkeypatch.setattr(representations, "CHUNK", 64)
    rows = np.random.default_rng(4).normal(size=(1_000, 6)).astype(np.float32)
    latent = PrincipalComponents(size=2).fit(rows).transform(rows)
    # Every row is still transformed, in chunks, and the draw is fixed by the seed.
    assert latent.shape == (1_000, 2)
    assert np.array_equal(latent, PrincipalComponents(size=2).fit(rows).transform(rows))


@needs_torch
def test_the_autoencoder_keeps_what_no_straight_line_can() -> None:
    rows, later = curved_rows(5_000, 5), curved_rows(2_000, 6)
    groups = ["feature"] * rows.shape[1]
    network = Network(hidden=(64, 32), updates=1_500, batch=256)

    fitted = Autoencoder(size=2, network=network).fit(rows)
    again = Autoencoder(size=2, network=network).fit(rows)

    linear = PrincipalComponents(size=2).fit(rows)
    assert fitted.transform(later).shape == (2_000, 2)
    assert (
        fitted.variance_kept(later, groups)["all"]
        > linear.variance_kept(later, groups)["all"] + 0.15
    )
    # The same rows and seed give the same network.
    assert np.array_equal(fitted.transform(later), again.transform(later))


@needs_torch
def test_the_autoencoder_holds_for_events_it_has_not_seen() -> None:
    # Fewer Events than the network has hidden units, each repeated for its Targets: what their
    # twenty columns share is learnt, what each of them is by chance is not.
    def rows_of(events: int, seed: int) -> np.ndarray:
        rng = np.random.default_rng(seed)
        shared = rng.normal(size=(events, 4)) @ np.random.default_rng(9).normal(size=(4, 20))
        content = shared + 2 * rng.normal(size=(events, 20))
        return np.repeat(content, 10, axis=0).astype(np.float32)

    seen, unseen = rows_of(150, 1), rows_of(300, 2)
    groups = ["content"] * 20
    kept = {}
    for dropout in (0.0, 0.3):
        network = Network(hidden=(256, 128), dropout=dropout, updates=1_500, batch=256)
        fitted = Autoencoder(size=4, network=network).fit(seen)
        kept[dropout] = fitted.variance_kept(unseen, groups)["all"]
    assert kept[0.3] > kept[0.0] + 0.05


@needs_torch
def test_training_leaves_pytorch_out_of_the_process() -> None:
    import subprocess
    import sys

    # On macOS a process that has loaded PyTorch's OpenMP runtime ends when LightGBM loads its own.
    code = """
import sys
import numpy as np
from disprop.forecast.autoencoder import Network
from disprop.forecast.models import BoostedQuantiles
from disprop.forecast.representations import Autoencoder

rows = np.random.default_rng(0).normal(size=(500, 6)).astype(np.float32)
small = Network(hidden=(8,), updates=5, batch=32)
latent = Autoencoder(size=2, network=small).fit(rows).transform(rows)
BoostedQuantiles(levels=(0.5,), rounds=2).fit(latent, rows[:, 0])
print("torch" in sys.modules)
"""
    found = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)
    assert found.stdout.strip() == "False"


def test_a_failed_training_says_why() -> None:
    # Rows without a column make no network, with PyTorch or without it.
    with pytest.raises(RuntimeError, match=r"the autoencoder's training failed: .*Error"):
        train_apart(np.zeros((5, 0), np.float32), 1, Network(updates=-1), 0)


def test_layers_run_as_the_network_they_come_from() -> None:
    rng = np.random.default_rng(6)
    first = (np.array([[1.0, -1.0], [0.5, 0.5]]), np.array([0.0, 1.0]))
    last = (np.array([[2.0, 1.0]]), np.array([-1.0]))
    rows = rng.normal(size=(50, 2))
    hidden = np.column_stack([rows[:, 0] - rows[:, 1], rows.sum(axis=1) / 2 + 1])
    from scipy.stats import norm

    gelu = hidden * norm.cdf(hidden)
    assert run([first, last], rows)[:, 0] == pytest.approx(2 * gelu[:, 0] + gelu[:, 1] - 1)


def test_every_lightgbm_forecaster_gets_the_same_budget() -> None:
    features, autoencoder, pca = (
        FORECASTERS[name].trials for name in ("features", "autoencoder", "pca")
    )
    assert len(features) == len(autoencoder) == len(pca) == 12
    assert [trial.model for trial in features] == [trial.model for trial in autoencoder]
    assert autoencoder == pca
    drawn = [
        (trial.representation["size"], trial.model["params"]["min_data_in_leaf"])
        for trial in autoencoder
    ]
    # Each number of latent values meets each leaf size once.
    assert sorted(drawn) == sorted(
        (size, smallest) for size in LATENT_SIZES for smallest in SMALLEST_LEAVES
    )
