"""The FinBERT tone of every Event disclosure (spec 11.3): the sentiment baseline's content
representation, from the sentences of the narrative the Shock statement task reads."""

from typing import Any

import polars as pl

from disprop import checks
from disprop.finbert import load_classifier, runtime, sentences, tone
from disprop.pipeline import Context, Read, Step
from disprop.statements import narrative
from disprop.steps.disclosures import (
    disclosure,
    disclosure_blocks,
    disclosure_lookup,
    disclosure_row,
)
from disprop.steps.events import event_disclosure_accessions

FINBERT_TONE_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    # The Knowledge time: the tone is the disclosure's own.
    "accepted_at": pl.Datetime("us", "UTC"),
    "sentences": pl.UInt32(),
    "neutral": pl.UInt32(),
    "positive": pl.UInt32(),
    "negative": pl.UInt32(),
    # The share of positive sentences less the share of negative ones.
    "net_tone": pl.Float64(),
    "positive_probability": pl.Float64(),
    "negative_probability": pl.Float64(),
}


def _tone_reads(context: Context, accession: str) -> dict[str, Read]:
    filing = disclosure_lookup(context)[accession]
    return {
        "disclosures": disclosure_row(context, accession),
        "disclosure_documents": [accession],
        # A disclosure that needed classifying has a tone because it was classified an Event.
        "disclosure_classes": [accession] if filing["needs_classification"] else [],
    }


def _finbert_tone(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    texts = sentences(text for _, text in narrative(disclosure_blocks(context, accession)))
    classify = context.shared("finbert", [], load_classifier)
    row: dict[str, Any] = {
        "cik": filing["cik"],
        "accession": accession,
        "accepted_at": filing["accepted_at"],
        **tone(classify(texts)),
    }
    return pl.DataFrame([row], schema=FINBERT_TONE_SCHEMA)


FINBERT_TONE = Step(
    name="finbert_tone",
    version="1",
    compute=_finbert_tone,
    partitions=event_disclosure_accessions,
    inputs=("disclosures", "disclosure_classes", "disclosure_documents"),
    reads=_tone_reads,
    parameters=lambda _: runtime(),
    checks=(
        checks.schema(FINBERT_TONE_SCHEMA),
        checks.not_null("accession", "sentences", "neutral", "positive", "negative"),
        checks.in_range("net_tone", -1.0, 1.0),
    ),
)

STEPS = (FINBERT_TONE,)
