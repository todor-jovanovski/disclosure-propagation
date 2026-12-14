"""Pre-fills as proposed labels: the pre-fill model's outputs in each component's label form.

A proposal keeps the model's values where the label has the same field and leaves the rest for the
author: Novelty, which the pre-fill does not judge, stays empty. A Shock card's statements become
one entry per Channel, direction, Scope and timing, quoting the first statement of each.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import polars as pl

from disprop.gold.labels import NOT_APPLICABLE, Prefill
from disprop.pipeline import Context


@dataclass(frozen=True)
class Proposal:
    label: dict[str, Any]
    shown: Prefill


def passage_proposal(output: dict[str, Any]) -> dict[str, Any]:
    """A passage's Link extraction as its label."""

    def without_passage(record: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in record.items() if key != "passage"}

    return {
        "relationships": [without_passage(record) for record in output["links"]],
        "unnamed_dependencies": [
            without_passage(record) for record in output["unnamed_dependencies"]
        ],
        "note": "",
    }


def class_proposal(component: str, decision: bool, quote: str) -> dict[str, Any]:
    field = "releases_results_or_guidance" if component == "six_k" else "officer_change"
    return {field: decision, "quote": quote if decision else "", "note": ""}


def card_proposal(
    statements: list[dict[str, Any]],
    release_kind: str | None,
    is_event: bool,
) -> dict[str, Any]:
    """A disclosure's statements as Shock card entries, one per combination."""
    entries: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    for statement in statements:
        key = (
            statement["channel"],
            statement["quantity_direction"],
            statement["scope"],
            statement["timing"],
        )
        entries.setdefault(
            key,
            {
                "channel": key[0],
                "quantity_direction": key[1],
                "scope": key[2],
                "timing": key[3],
                "control_subtype": statement["control_subtype"],
                "quote": statement["quote"],
            },
        )
    return {
        "is_event": is_event,
        "release_kind": (release_kind or NOT_APPLICABLE) if is_event else NOT_APPLICABLE,
        "entries": list(entries.values()) if is_event else [],
        "note": "",
    }


def _digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def _shown(row: Mapping[str, Any]) -> Prefill:
    return Prefill(model=row["model"], digest=_digest(dict(row)))


def _partition(context: Context, dataset: str, accession: str) -> pl.DataFrame | None:
    if not context.tables.exists(dataset, accession):
        return None
    return context.tables.read(dataset, [accession])


def proposal(context: Context, component: str, item: dict[str, Any]) -> Proposal | None:
    """The pre-fill of an item as a proposed label, or None when it has not run."""
    accession = item["accession"]
    if component == "annual_reports":
        frame = _partition(context, "prefill_passages", accession)
        key = item["item"].split(":", 1)[1]
        rows = None if frame is None else frame.filter(pl.col("passage_key") == key)
        if rows is None or rows.is_empty():
            return None
        row = rows.row(0, named=True)
        return Proposal(passage_proposal(json.loads(row["output"])), _shown(row))
    if component in ("six_k", "officer_change"):
        classes = _partition(context, "prefill_classes", accession)
        if classes is None or classes.is_empty():
            return None
        row = classes.row(0, named=True)
        label = class_proposal(component, row["decision"], row["quote"])
        return Proposal(label, _shown(row))
    if component == "shock_cards":
        cards = _partition(context, "prefill_cards", accession)
        if cards is None or cards.is_empty():
            return None
        card = cards.row(0, named=True)
        classes = _partition(context, "prefill_classes", accession)
        is_event = True
        if classes is not None and not classes.is_empty():
            is_event = bool(classes.item(0, "decision"))
        statements = json.loads(card["statements"])
        label = card_proposal(statements, card["release_kind"], is_event)
        return Proposal(label, _shown({**card, "is_event": is_event}))
    return None
