"""The Gold set's files in git: the drawn sample and the author's labels (ADR-0023).

`gold/sample` holds the units and items as drawn, with the draw's manifest, and `gold/labels` one
JSON Lines file per component, appended to and never rewritten. Both are small: SEC identifiers,
strata from SEC data and the author's decisions with quotes from public filings. Nothing derived
from licensed prices is kept, so the size tercile a unit was drawn by is recomputed from the store
when needed. They must not change under a recomputed store, so they live in git, not in `data/`.
"""

import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import polars as pl

from disprop.gold.labels import LABELS, LabelRecord

DATETIME_FORMAT = "%Y-%m-%dT%H:%M:%SZ"

UNIT_COLUMNS: dict[str, pl.DataType] = {
    "component": pl.String(),
    "accession": pl.String(),
    "cik": pl.Int64(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "era": pl.String(),
    "filer_type": pl.String(),
    "kind": pl.String(),
    # Whether the unit is an Event only once classified: a 6-K, or an 8-K whose only Event item
    # is 5.02.
    "needs_classification": pl.Boolean(),
    "sic": pl.String(),
    "sector": pl.String(),
    "split": pl.String(),
    "stratum": pl.String(),
    "stratum_population": pl.Int64(),
    "stratum_sample": pl.Int64(),
    # Shock cards: Events wanted from the stratum, and the unit's place in its reserve.
    "quota": pl.Int64(),
    "reserve": pl.Int64(),
}

ITEM_COLUMNS: dict[str, pl.DataType] = {
    "component": pl.String(),
    "item": pl.String(),
    "accession": pl.String(),
    "cik": pl.Int64(),
    "split": pl.String(),
    "blind": pl.Boolean(),
    # The item's stratum within its unit or pool, and its chance of being drawn from it, given
    # the unit: 1 for a report's selected passages and the reserve's disclosures.
    "item_stratum": pl.String(),
    "item_population": pl.Int64(),
    "item_sample": pl.Int64(),
    "passage": pl.Int32(),
    "passage_key": pl.String(),
    "reserve": pl.Int64(),
}


class SampleExistsError(RuntimeError):
    """A drawn sample is never redrawn over, since labels refer to its items."""


class GoldStore:
    def __init__(self, root: Path) -> None:
        self.root = root

    @property
    def units_path(self) -> Path:
        return self.root / "sample" / "units.csv"

    @property
    def items_path(self) -> Path:
        return self.root / "sample" / "items.csv"

    @property
    def manifest_path(self) -> Path:
        return self.root / "sample" / "manifest.json"

    def labels_path(self, component: str) -> Path:
        if component not in LABELS:
            raise KeyError(f"unknown Gold set component {component!r}")
        return self.root / "labels" / f"{component}.jsonl"

    def units(self) -> pl.DataFrame:
        return _read(self.units_path, UNIT_COLUMNS)

    def items(self) -> pl.DataFrame:
        return _read(self.items_path, ITEM_COLUMNS)

    def write_units(self, units: pl.DataFrame, manifest: Mapping[str, Any]) -> None:
        self._write(self.units_path, units, UNIT_COLUMNS, "units", manifest)

    def write_items(self, items: pl.DataFrame, manifest: Mapping[str, Any]) -> None:
        self._write(self.items_path, items, ITEM_COLUMNS, "items", manifest)

    def manifest(self) -> dict[str, Any]:
        if not self.manifest_path.exists():
            return {}
        return json.loads(self.manifest_path.read_text())

    def _write(
        self,
        path: Path,
        frame: pl.DataFrame,
        schema: Mapping[str, pl.DataType],
        phase: str,
        manifest: Mapping[str, Any],
    ) -> None:
        if path.exists():
            raise SampleExistsError(f"{path} exists; the Gold set sample is drawn once")
        path.parent.mkdir(parents=True, exist_ok=True)
        frame.select(schema.keys()).cast(pl.Schema(schema)).write_csv(
            path, datetime_format=DATETIME_FORMAT
        )
        manifests = self.manifest()
        manifests[phase] = dict(manifest)
        self.manifest_path.write_text(json.dumps(manifests, indent=2, sort_keys=True) + "\n")

    def append_label(self, component: str, record: LabelRecord) -> None:
        LABELS[component].model_validate(record.label)
        path = self.labels_path(component)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as file:
            file.write(record.model_dump_json() + "\n")

    def label_history(self, component: str) -> list[LabelRecord]:
        path = self.labels_path(component)
        if not path.exists():
            return []
        return [
            LabelRecord.model_validate_json(line)
            for line in path.read_text().splitlines()
            if line.strip()
        ]

    def labels(self, component: str) -> dict[str, LabelRecord]:
        """Each item's latest label."""
        return {record.item: record for record in self.label_history(component)}


def _read(path: Path, schema: Mapping[str, pl.DataType]) -> pl.DataFrame:
    if not path.exists():
        return pl.DataFrame(schema=dict(schema))
    return pl.read_csv(path, schema=dict(schema))
