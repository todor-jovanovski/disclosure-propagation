"""Accuracy against the Gold set, weighted back to the corpus, with firm-bootstrap intervals.

Every measure is a ratio of weighted sums over items, such as precision, true positives over
predicted positives, or F1, twice the true positives over twice the true positives plus the false
ones. An item's weight is the inverse of its chance of being drawn, so a measure describes the
corpus rather than the sample. Intervals resample firms, since a firm's items share wording and
counterparties: each replicate draws as many firms as there are, with replacement, and recomputes
the measure from their sums (spec 9.2).
"""

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import numpy as np
import polars as pl

from disprop.entities import normalize_name

REPLICATES = 2_000
LEVEL = 0.95
NOVELTY_ORDER = {"new": 0, "changed": 1, "reiterated": 2}


@dataclass(frozen=True)
class Estimate:
    value: float | None
    low: float | None
    high: float | None
    # Items, and the firms resampled.
    items: int
    firms: int

    def as_json(self) -> dict[str, Any]:
        return {
            "value": self.value,
            "low": self.low,
            "high": self.high,
            "items": self.items,
            "firms": self.firms,
        }


def _ratio(sums: np.ndarray) -> float | None:
    return None if sums[1] == 0 else float(sums[0] / sums[1])


def estimate(
    frame: pl.DataFrame,
    columns: Sequence[str],
    statistic: Callable[[np.ndarray], float | None] = _ratio,
    *,
    seed: int = 0,
    replicates: int = REPLICATES,
) -> Estimate:
    """A statistic of the weighted sums of some columns, with its firm-bootstrap interval.

    `frame` holds one row per item with `cik`, `weight` and the columns; the statistic receives
    the columns' weighted sums in order.
    """
    if frame.is_empty():
        return Estimate(None, None, None, 0, 0)
    per_firm = (
        frame.group_by("cik")
        .agg((pl.col(column) * pl.col("weight")).sum() for column in columns)
        .sort("cik")
    )
    sums = per_firm.select(columns).to_numpy().astype(float)
    value = statistic(sums.sum(axis=0))
    firms = sums.shape[0]
    rng = np.random.default_rng(seed)
    draws = rng.integers(0, firms, size=(replicates, firms))
    counts = np.stack([np.bincount(row, minlength=firms) for row in draws])
    values = [statistic(replicate) for replicate in counts @ sums]
    finite = np.array([v for v in values if v is not None], dtype=float)
    if value is None or finite.size == 0:
        return Estimate(value, None, None, frame.height, firms)
    tail = (1 - LEVEL) / 2 * 100
    low, high = np.percentile(finite, [tail, 100 - tail])
    return Estimate(value, float(low), float(high), frame.height, firms)


def precision_recall_f1(frame: pl.DataFrame, seed: int = 0) -> dict[str, Estimate]:
    """From columns `tp`, `fp` and `fn` per item."""
    scored = frame.with_columns(
        (pl.col("tp") + pl.col("fp")).alias("_predicted"),
        (pl.col("tp") + pl.col("fn")).alias("_true"),
        (2 * pl.col("tp")).alias("_tp2"),
        (2 * pl.col("tp") + pl.col("fp") + pl.col("fn")).alias("_f1"),
    )
    return {
        "precision": estimate(scored, ["tp", "_predicted"], seed=seed),
        "recall": estimate(scored, ["tp", "_true"], seed=seed),
        "f1": estimate(scored, ["_tp2", "_f1"], seed=seed),
    }


def macro_f1(frame: pl.DataFrame, classes: Sequence[str], seed: int = 0) -> Estimate:
    """The mean F1 over classes present in the labels or the predictions.

    `frame` holds `tp_<class>`, `fp_<class>` and `fn_<class>` per item.
    """
    columns: list[str] = []
    scored = frame
    for name in classes:
        scored = scored.with_columns(
            (2 * pl.col(f"tp_{name}")).alias(f"_a_{name}"),
            (2 * pl.col(f"tp_{name}") + pl.col(f"fp_{name}") + pl.col(f"fn_{name}")).alias(
                f"_b_{name}"
            ),
        )
        columns += [f"_a_{name}", f"_b_{name}"]

    def statistic(sums: np.ndarray) -> float | None:
        scores = [sums[i] / sums[i + 1] for i in range(0, len(sums), 2) if sums[i + 1] > 0]
        return float(np.mean(scores)) if scores else None

    return estimate(scored, columns, statistic, seed=seed)


# --- Weights ----------------------------------------------------------------------------------


def item_weights(items: pl.DataFrame, units: pl.DataFrame) -> pl.DataFrame:
    """Add `weight`, the inverse of each item's chance of being drawn: its unit's, from its
    explicit stratum, times its own within the unit or pool."""
    chances = units.select(
        "component",
        "accession",
        (pl.col("stratum_sample") / pl.col("stratum_population")).alias("_unit"),
    ).unique(["component", "accession"])
    joined = items.join(chances, on=["component", "accession"], how="left")
    within = pl.col("item_sample") / pl.col("item_population")
    return joined.with_columns((1 / (pl.col("_unit") * within)).alias("weight")).drop("_unit")


def reserve_weights(items: pl.DataFrame, units: pl.DataFrame) -> pl.DataFrame:
    """Shock card weights: labeled in reserve order, a stratum's labeled disclosures stand for its
    whole frame, so each weighs the frame's size over how many of them were labeled.

    `items` holds the labeled Shock card items.
    """
    population = (
        units.filter(pl.col("component") == "shock_cards")
        .select("split", pl.col("stratum").alias("item_stratum"), "stratum_population")
        .unique(["split", "item_stratum"])
    )
    labeled = items.group_by("split", "item_stratum").len("_labeled")
    return (
        items.join(population, on=["split", "item_stratum"], how="left")
        .join(labeled, on=["split", "item_stratum"])
        .with_columns((pl.col("stratum_population") / pl.col("_labeled")).alias("weight"))
        .drop("stratum_population", "_labeled")
    )


# --- Matching ---------------------------------------------------------------------------------


def same_name(first: str, second: str) -> bool:
    """Whether two names as written name the same counterparty: equal once normalized, or one
    the other's leading words, as "Ford" and "Ford Motor Company"."""
    a, b = normalize_name(first), normalize_name(second)
    if not a or not b:
        return False
    return a == b or b.startswith(f"{a} ") or a.startswith(f"{b} ")


def match(
    gold: Sequence[Mapping[str, Any]], predicted: Sequence[Mapping[str, Any]]
) -> list[tuple[int, int]]:
    """One-to-one pairs of gold and predicted records with the same role and counterparty."""
    pairs: list[tuple[int, int]] = []
    used: set[int] = set()
    for i, truth in enumerate(gold):
        for j, guess in enumerate(predicted):
            if j in used or guess["role"] != truth["role"]:
                continue
            if same_name(truth["counterparty"], guess["counterparty"]):
                pairs.append((i, j))
                used.add(j)
                break
    return pairs


def record_counts(
    gold: Sequence[Mapping[str, Any]], predicted: Sequence[Mapping[str, Any]]
) -> dict[str, int]:
    pairs = match(gold, predicted)
    return {"tp": len(pairs), "fp": len(predicted) - len(pairs), "fn": len(gold) - len(pairs)}


def attribute_agreement(
    pairs: Iterable[tuple[Mapping[str, Any], Mapping[str, Any]]], fields: Sequence[str]
) -> dict[str, tuple[int, int]]:
    """For each field, how many matched pairs agree, of how many."""
    agree = dict.fromkeys(fields, 0)
    total = 0
    for truth, guess in pairs:
        total += 1
        for name in fields:
            agree[name] += truth.get(name) == guess.get(name)
    return {name: (agree[name], total) for name in fields}


# --- Shock cards ------------------------------------------------------------------------------


def card_entries(statements: Sequence[Mapping[str, Any]]) -> dict[tuple[str, ...], str | None]:
    """A disclosure's statements as entries: each combination of Channel, direction, Scope and
    timing with its Novelty, new if any statement is new, else changed if any is changed."""
    entries: dict[tuple[str, ...], str | None] = {}
    for statement in statements:
        key = (
            statement["channel"],
            statement["quantity_direction"],
            statement["scope"],
            statement["timing"],
        )
        novelty = statement.get("novelty")
        current = entries.get(key)
        if key not in entries or (
            novelty is not None
            and (current is None or NOVELTY_ORDER[novelty] < NOVELTY_ORDER[current])
        ):
            entries[key] = novelty
    return entries


def card_counts(
    gold: Mapping[tuple[str, ...], str | None],
    predicted: Mapping[tuple[str, ...], str | None],
    channels: Sequence[str],
) -> dict[str, int]:
    """Entry and per-Channel true and false positives, and Novelty agreement on shared entries."""
    shared = set(gold) & set(predicted)
    counts = {
        "tp": len(shared),
        "fp": len(set(predicted) - shared),
        "fn": len(set(gold) - shared),
        "novelty_agree": sum(
            gold[key] == predicted[key] for key in shared if predicted[key] is not None
        ),
        "novelty_judged": sum(predicted[key] is not None for key in shared),
    }
    gold_channels = {key[0] for key in gold}
    predicted_channels = {key[0] for key in predicted}
    for channel in channels:
        truth, guess = channel in gold_channels, channel in predicted_channels
        counts[f"tp_{channel}"] = int(truth and guess)
        counts[f"fp_{channel}"] = int(guess and not truth)
        counts[f"fn_{channel}"] = int(truth and not guess)
    return counts
