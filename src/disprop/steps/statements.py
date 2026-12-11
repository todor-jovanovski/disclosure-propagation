"""Shock statements of every Event disclosure, split and typed per window (spec 6.2-6.3).

The Research model reads each disclosure's masked narrative in windows, several windows at once
when the server batches requests; a statement counts only when its quote is found in its window.
Counterparties keep the names the quote writes, for entity resolution when cards are assembled.
"""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.extraction import names_in, verified
from disprop.pipeline import Context, Step
from disprop.statements import (
    STATEMENT_TASK,
    ShockStatements,
    narrative,
    render,
    split_statements,
    window_text,
    windows,
)
from disprop.steps.disclosures import disclosure, disclosure_blocks
from disprop.steps.events import event_disclosure_accessions
from disprop.steps.figures import masked_disclosure_reads
from disprop.steps.masking import source_mask

SHOCK_STATEMENTS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # The statement's window and its number within the disclosure, in reading order.
    "window": pl.Int32(),
    "statement": pl.Int32(),
    "quote": pl.String(),
    "channel": pl.String(),
    "subject": pl.String(),
    "quantity_direction": pl.String(),
    "tone": pl.String(),
    "scope": pl.String(),
    "timing": pl.String(),
    "magnitude": pl.String(),
    "stated_change": pl.String(),
    "control_subtype": pl.String(),
    "counterparties": pl.List(pl.Struct({"name": pl.String(), "role": pl.String()})),
    # A Verified quote, and every counterparty named as written in it.
    "quote_verified": pl.Boolean(),
    "counterparties_found": pl.Boolean(),
}


def _accessions(context: Context) -> list[str]:
    return event_disclosure_accessions(context)


def _shock_statements(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    mask = source_mask(context, filing["cik"], filing["accepted_at"])
    client = research_model.client(context)
    accepted = filing["accepted_at"].date().isoformat()
    items = filing["items"] or []

    def run(window: Sequence[tuple[str, str]]) -> ShockStatements:
        message = render(filing["form"], items, accepted, mask(window_text(window)))
        return client.run(STATEMENT_TASK, message)

    grouped = windows(narrative(disclosure_blocks(context, accession)))
    # A failed window re-raises here only after the other windows' calls are done and cached.
    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        per_window = list(pool.map(lambda window: split_statements(run, window), grouped))
    rows: list[dict[str, Any]] = []
    for number, results in enumerate(per_window):
        for window, output in results:
            text = mask(window_text(window))
            for statement in output.statements:
                rows.append(
                    {
                        "cik": filing["cik"],
                        "accession": accession,
                        "accepted_at": filing["accepted_at"],
                        "window": number,
                        "statement": len(rows),
                        **statement.model_dump(),
                        "quote_verified": verified(statement.quote, text),
                        "counterparties_found": all(
                            names_in(party.name, statement.quote)
                            for party in statement.counterparties
                        ),
                    }
                )
    return pl.DataFrame(rows, schema=SHOCK_STATEMENTS_SCHEMA)


SHOCK_STATEMENTS = Step(
    name="shock_statements",
    version="1",
    compute=_shock_statements,
    partitions=_accessions,
    inputs=(
        "disclosures",
        "disclosure_classes",
        "disclosure_documents",
        "aliases",
        "annual_reports",
        "brand_names",
    ),
    reads=masked_disclosure_reads,
    parameters=research_model.step_parameters(STATEMENT_TASK),
    checks=(
        checks.schema(SHOCK_STATEMENTS_SCHEMA),
        checks.not_null("accession", "statement", "quote", "channel"),
        checks.unique("accession", "statement"),
    ),
)

STEPS = (SHOCK_STATEMENTS,)
