"""The autoencoder's network: trained with PyTorch, then run as plain matrices (ADR-0027).

It narrows its input through hidden layers to a few latent values and widens them back, trained to
return its own input with the least squared error (Hinton and Salakhutdinov 2006). An Event's
features repeat for each of its Targets, so a year of rows holds far fewer distinct ones than it
seems, and a network this wide would learn them by heart: dropout keeps what it learns true of the
next year's Events. The shape and the training were fixed on feature rows alone
(docs/thesis/notes.md, chapter 7).

Training runs in a process of its own: PyTorch and LightGBM each bring an OpenMP runtime, and
macOS ends a process that loads both. It runs on the CPU, where the same rows and seed gave the
same network to the bit with one, four or eight threads, and needs the `autoencoder` extra
(`uv sync --extra autoencoder`). The trained layers are arrays, so using them needs neither.
"""

import importlib
import pickle
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import pairwise
from typing import Any

import numpy as np
from scipy.special import ndtr

# Each layer's weights and biases.
type Layers = list[tuple[np.ndarray, np.ndarray]]


@dataclass(frozen=True)
class Network:
    """The hidden layers from the input to the latent values, mirrored on the way back, and how
    long and fast they train."""

    hidden: tuple[int, ...] = (512, 256)
    # The share of each hidden layer's units left out of every update (Srivastava et al. 2014).
    dropout: float = 0.1
    updates: int = 6_000
    batch: int = 1_024
    # The peak learning rate of a one-cycle schedule (Smith and Topin 2019), under AdamW.
    peak_rate: float = 8e-3


def train(rows: np.ndarray, size: int, network: Network, seed: int) -> tuple[Layers, Layers]:
    """The encoder to `size` latent values and the decoder back, trained on `rows`."""
    try:
        torch: Any = importlib.import_module("torch")
    except ModuleNotFoundError as error:
        raise RuntimeError("the autoencoder needs PyTorch: uv sync --extra autoencoder") from error
    torch.manual_seed(seed)

    def build(widths: Sequence[int]) -> Any:
        *hidden, last = [torch.nn.Linear(wide, narrow) for wide, narrow in pairwise(widths)]
        modules = [
            module
            for layer in hidden
            for module in (layer, torch.nn.GELU(), torch.nn.Dropout(network.dropout))
        ]
        return torch.nn.Sequential(*modules, last)

    widths = [rows.shape[1], *network.hidden, size]
    encoder, decoder = build(widths), build(widths[::-1])
    weights = [*encoder.parameters(), *decoder.parameters()]
    optimizer = torch.optim.AdamW(weights, lr=network.peak_rate)
    schedule = torch.optim.lr_scheduler.OneCycleLR(
        optimizer, max_lr=network.peak_rate, total_steps=network.updates
    )
    inputs = torch.from_numpy(rows)
    for _ in range(network.updates):
        batch = inputs[torch.randint(len(inputs), (network.batch,))]
        loss = torch.nn.functional.mse_loss(decoder(encoder(batch)), batch)
        optimizer.zero_grad()
        loss.backward()
        optimizer.step()
        schedule.step()

    def layers(model: Any) -> Layers:
        linear = [module for module in model if isinstance(module, torch.nn.Linear)]
        return [(one.weight.detach().numpy(), one.bias.detach().numpy()) for one in linear]

    return layers(encoder), layers(decoder)


def train_apart(rows: np.ndarray, size: int, network: Network, seed: int) -> tuple[Layers, Layers]:
    """`train` in a Python process of its own, which this module is the program of."""
    done = subprocess.run(
        [sys.executable, "-m", __name__],
        input=pickle.dumps((rows, size, network, seed), pickle.HIGHEST_PROTOCOL),
        capture_output=True,
        check=False,
    )
    if done.returncode:
        said = done.stderr.decode(errors="replace").strip().splitlines()
        reason = said[-1] if said else f"exit code {done.returncode}"
        raise RuntimeError(f"the autoencoder's training failed: {reason}")
    return pickle.loads(done.stdout)


def run(layers: Layers, rows: np.ndarray) -> np.ndarray:
    """What trained layers make of some rows."""
    *hidden, (weights, biases) = layers
    for wide, bias in hidden:
        values = rows @ wide.T + bias
        # The GELU between the layers: each value times the normal probability below it.
        rows = values * ndtr(values)
    return rows @ weights.T + biases


if __name__ == "__main__":
    sys.stdout.buffer.write(pickle.dumps(train(*pickle.loads(sys.stdin.buffer.read()))))
