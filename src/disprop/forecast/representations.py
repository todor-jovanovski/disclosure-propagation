"""Feature representations: the form in which a model reads a forecast's features (ADR-0027).

The main model reads the features themselves. Beside it, the same model reads each row compressed
into a few latent values, by an autoencoder pretrained for nothing but that or, as the linear
yardstick, by principal components. Both learn from feature rows alone: a representation's interface
takes no outcome, so none can reach it, and it is fitted on the rows its model is fitted on, so
neither calibration nor test years shape it.

Both compressions read the same scaled columns. A column's values become normal scores of their
ranks among the fitting rows (ties at their middle rank), centred and scaled to unit variance, so
heavy tails and sparse counts share one scale, on which no value counts for more than five standard
deviations: a column that is almost always empty would otherwise dominate the error in the few rows
that fill it. A missing value reads as the column's mean, with an indicator column that says so, and
a constant column is left out.

The autoencoder's network and its training are in `autoencoder`.
"""

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np
from scipy.special import ndtri

from disprop.forecast.autoencoder import Layers, Network, run, train_apart

# A column's rank transform is kept at its values, or at this many quantiles when it has more.
KNOTS = 1_000
# Scaled values are held within this many standard deviations.
MAX_SCORE = 5.0
# A compression learns from at most this many of the fitting rows, drawn with its seed, which
# bounds its memory; the autoencoder sees each of them about twenty times.
MAX_ROWS = 300_000
# Rows scaled at once when a whole matrix is transformed.
CHUNK = 65_536


class Representation(Protocol):
    """Turns features into what the model reads, having learnt from feature rows alone."""

    def fit(self, features: np.ndarray) -> "Representation": ...

    def transform(self, features: np.ndarray) -> np.ndarray: ...

    def variance_kept(self, features: np.ndarray, groups: Sequence[str]) -> dict[str, float]:
        """The share of the features' variance that survives, per feature group and in all; empty
        for a representation that loses none."""
        ...


@dataclass
class Unchanged:
    """The features as they are."""

    def fit(self, features: np.ndarray) -> "Unchanged":
        return self

    def transform(self, features: np.ndarray) -> np.ndarray:
        return features

    def variance_kept(self, features: np.ndarray, groups: Sequence[str]) -> dict[str, float]:
        return {}


@dataclass(frozen=True)
class _Column:
    """One input column's scale: its values in order and the score of each."""

    index: int
    values: np.ndarray
    scores: np.ndarray


@dataclass(frozen=True)
class NormalScores:
    """The scale on which both compressions read the features, learnt from fitting rows."""

    columns: tuple[_Column, ...]
    # Columns with missing values among the fitting rows, and the share missing.
    missing: tuple[tuple[int, float], ...]

    @classmethod
    def of(cls, features: np.ndarray) -> "NormalScores":
        columns, missing = [], []
        for index in range(features.shape[1]):
            values = features[:, index]
            present = values[~np.isnan(values)]
            share = 1 - len(present) / len(values)
            if 0 < share < 1:
                missing.append((index, share))
            column = _scale(index, present)
            if column is not None:
                columns.append(column)
        return cls(tuple(columns), tuple(missing))

    @property
    def origins(self) -> list[int]:
        """The input column behind each scaled one."""
        return [column.index for column in self.columns] + [index for index, _ in self.missing]

    def transform(self, features: np.ndarray) -> np.ndarray:
        scaled = np.zeros((len(features), len(self.columns) + len(self.missing)), np.float32)
        for position, column in enumerate(self.columns):
            values = features[:, column.index]
            scores = np.interp(values, column.values, column.scores)
            scaled[:, position] = np.where(np.isnan(values), 0.0, scores)
        for position, (index, share) in enumerate(self.missing, len(self.columns)):
            indicator = np.isnan(features[:, index]) - share
            scaled[:, position] = indicator / np.sqrt(share * (1 - share))
        return np.clip(scaled, -MAX_SCORE, MAX_SCORE, out=scaled)


def _scale(index: int, present: np.ndarray) -> _Column | None:
    """A column's scale from its present values, or None when they are all the same."""
    values, counts = np.unique(present, return_counts=True)
    if len(values) > KNOTS:
        quantiles = np.quantile(present, (np.arange(KNOTS) + 0.5) / KNOTS)
        values, counts = np.unique(quantiles, return_counts=True)
    if len(values) < 2:
        return None
    ranks = (np.cumsum(counts) - counts / 2) / counts.sum()
    scores = ndtri(ranks)
    mean = np.average(scores, weights=counts)
    deviation = np.sqrt(np.average((scores - mean) ** 2, weights=counts))
    return _Column(index, values.astype(np.float64), (scores - mean) / deviation)


@dataclass
class Compression(ABC):
    """Compresses each row's scaled columns into `size` values, or half their number if fewer."""

    size: int
    seed: int = 0
    scale: NormalScores = field(init=False, repr=False)

    @abstractmethod
    def _learn(self, scaled: np.ndarray, size: int) -> None: ...

    @abstractmethod
    def _encode(self, scaled: np.ndarray) -> np.ndarray: ...

    @abstractmethod
    def _decode(self, latent: np.ndarray) -> np.ndarray: ...

    def fit(self, features: np.ndarray) -> "Compression":
        rows = len(features)
        if rows > MAX_ROWS:
            drawn = np.random.default_rng(self.seed).choice(rows, MAX_ROWS, replace=False)
            features = features[np.sort(drawn)]
        self.scale = NormalScores.of(features)
        scaled = self.scale.transform(features)
        self._learn(scaled, max(1, min(self.size, scaled.shape[1] // 2)))
        return self

    def transform(self, features: np.ndarray) -> np.ndarray:
        """Each row's latent values."""
        return np.concatenate(
            [
                self._encode(self.scale.transform(features[start : start + CHUNK]))
                for start in range(0, max(len(features), 1), CHUNK)
            ]
        )

    def variance_kept(self, features: np.ndarray, groups: Sequence[str]) -> dict[str, float]:
        """How much of the scaled columns' variation around the fitting rows' mean the latent
        values return, one less the squared error over it, by feature group and in all."""
        labels = np.array([groups[index] for index in self.scale.origins])
        error, total = np.zeros(len(labels)), np.zeros(len(labels))
        for start in range(0, len(features), CHUNK):
            scaled = self.scale.transform(features[start : start + CHUNK])
            returned = self._decode(self._encode(scaled))
            error += ((scaled - returned) ** 2).sum(axis=0, dtype=np.float64)
            total += (scaled**2).sum(axis=0, dtype=np.float64)
        kept = {"all": float(1 - error.sum() / total.sum())}
        for group in dict.fromkeys(groups):
            members = labels == group
            if total[members].sum() > 0:
                kept[group] = float(1 - error[members].sum() / total[members].sum())
        return kept


@dataclass
class PrincipalComponents(Compression):
    """The directions along which the scaled columns vary most: the best linear compression."""

    directions: np.ndarray = field(init=False, repr=False)

    def _learn(self, scaled: np.ndarray, size: int) -> None:
        wide = scaled.astype(np.float64)
        _, vectors = np.linalg.eigh(wide.T @ wide / len(wide))
        directions = vectors[:, ::-1][:, :size]
        # An eigenvector's sign is arbitrary; its largest loading is made positive.
        largest = np.abs(directions).argmax(axis=0)
        signs = np.sign(directions[largest, np.arange(size)])
        self.directions = (directions * signs).astype(np.float32)

    def _encode(self, scaled: np.ndarray) -> np.ndarray:
        return scaled @ self.directions

    def _decode(self, latent: np.ndarray) -> np.ndarray:
        return latent @ self.directions.T


@dataclass
class Autoencoder(Compression):
    """A network that returns its input through a layer of `size` latent values."""

    network: Network = field(default_factory=Network)
    encoder: Layers = field(init=False, repr=False)
    decoder: Layers = field(init=False, repr=False)

    def _learn(self, scaled: np.ndarray, size: int) -> None:
        self.encoder, self.decoder = train_apart(scaled, size, self.network, self.seed)

    def _encode(self, scaled: np.ndarray) -> np.ndarray:
        return run(self.encoder, scaled)

    def _decode(self, latent: np.ndarray) -> np.ndarray:
        return run(self.decoder, latent)
