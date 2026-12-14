"""The drawn Gold set sample as a table, read from its files in git (ADR-0023).

The gold corpus selects its filings from it. The files are the record and change only when a
phase of the draw is added, so the step reads them whenever their content changes: their digest
is a parameter of its partition.
"""

import hashlib

import polars as pl

from disprop import checks
from disprop.gold.corpus import SAMPLE_SCHEMA, sample_rows
from disprop.gold.store import GoldStore
from disprop.pipeline import Context, Step


def _store(context: Context) -> GoldStore:
    return GoldStore(context.settings.gold_dir)


def _sample(context: Context, _: str) -> pl.DataFrame:
    store = _store(context)
    return sample_rows(store.units(), store.items())


def _digest(context: Context) -> dict[str, object]:
    store = _store(context)
    digest = hashlib.sha256()
    for path in (store.units_path, store.items_path):
        digest.update(path.read_bytes() if path.exists() else b"")
    return {"sample": digest.hexdigest()}


GOLD_SAMPLE = Step(
    name="gold_sample",
    version="1",
    compute=_sample,
    partitions=lambda _: ["all"],
    volatile=True,
    parameters=_digest,
    checks=(
        checks.schema(SAMPLE_SCHEMA),
        checks.not_null("component", "phase", "item", "accession", "cik"),
        checks.unique("component", "phase", "item"),
    ),
)

STEPS = (GOLD_SAMPLE,)
