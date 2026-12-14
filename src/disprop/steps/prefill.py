"""The Gold set's pre-fill: the Research model tasks run by the pre-fill model (spec 9.1).

Qwen3 proposes labels for the gold corpus's items with the same tasks, prompts and schemas as the
Research model, so the author corrects proposals of the kind the candidates make without seeing
any candidate's output (ADR-0012). The pre-fill reads the unmasked text the author labels, so its
quotes can be found there; it covers every item, including the passages the filter rejects and
the filings the keyword screens keep from the Research model, and stores each task's output
whole, which the labeling tool turns into a proposed label.
"""

import json
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.classification import (
    EARNINGS_EVENT_TASK,
    OFFICER_CHANGE_TASK,
    EarningsEvent,
    OfficerChange,
)
from disprop.classification import excerpt as classification_excerpt
from disprop.classification import render as classification_render
from disprop.extraction import LINK_TASK, LinkExtraction, WindowPassage, extract, windows
from disprop.extraction import render as link_render
from disprop.figures import FIGURES_TASK, ReportedFigures
from disprop.figures import excerpt as figures_excerpt
from disprop.figures import render as figures_render
from disprop.gold.corpus import ITEM
from disprop.gold.keys import with_passage_keys
from disprop.pipeline import Context, Read, Step
from disprop.statements import (
    STATEMENT_TASK,
    ShockStatements,
    narrative,
    split_statements,
    window_text,
)
from disprop.statements import render as statements_render
from disprop.statements import windows as statement_windows
from disprop.steps.annual_reports import filer_name as report_filer
from disprop.steps.disclosures import (
    SIX_K_FORMS,
    disclosure,
    disclosure_blocks,
    disclosure_row,
)
from disprop.steps.disclosures import filer_name as disclosure_filer
from disprop.tables import Rows

ROLE = "prefill"
CLASSIFIED = ("six_k", "officer_change", "shock_cards")

PREFILL_PASSAGES_SCHEMA: dict[str, pl.DataType] = {
    "accession": pl.String(),
    # The pre-fill model and its weights, as model@revision.
    "model": pl.String(),
    "passage": pl.Int32(),
    "passage_key": pl.String(),
    # The task's records of this passage, as JSON: {"links": [...], "unnamed_dependencies": [...]}.
    "output": pl.String(),
}

PREFILL_CLASSES_SCHEMA: dict[str, pl.DataType] = {
    "accession": pl.String(),
    # The pre-fill model and its weights, as model@revision.
    "model": pl.String(),
    "task": pl.String(),
    "decision": pl.Boolean(),
    "quote": pl.String(),
}

PREFILL_CARDS_SCHEMA: dict[str, pl.DataType] = {
    "accession": pl.String(),
    # The pre-fill model and its weights, as model@revision.
    "model": pl.String(),
    # Every window's statements, as a JSON list in reading order.
    "statements": pl.String(),
    "release_kind": pl.String(),
    "kind_quote": pl.String(),
}


def _items(context: Context, components: Sequence[str]) -> list[str]:
    """The gold corpus's items of these components, by accession; none outside the gold corpus."""
    if context.settings.corpus != "gold" or not context.tables.partitions("gold_sample"):
        return []
    sample = context.tables.read("gold_sample")
    chosen = sample.filter(pl.col("component").is_in(list(components)), pl.col("phase") == ITEM)
    return sorted(set(chosen.get_column("accession").to_list()))


def _model(context: Context) -> str:
    config = research_model.model_config(context, ROLE)
    return f"{config.model}@{config.revision}"


def _sample_rows(accession: str) -> Rows:
    return Rows.of(partitions=["all"], where={"accession": accession})


def _passages(context: Context, accession: str) -> pl.DataFrame:
    sample = context.tables.select("gold_sample", _sample_rows(accession))
    items = set(sample.filter(pl.col("phase") == ITEM).get_column("item").to_list())
    passages = with_passage_keys(context.tables.read("annual_report_passages", [accession]))
    wanted = passages.filter((pl.col("accession") + ":" + pl.col("passage_key")).is_in(items))
    if wanted.is_empty():
        return pl.DataFrame(schema=PREFILL_PASSAGES_SCHEMA)
    documents = context.tables.read("annual_report_documents", [accession])
    report = wanted.row(0, named=True)
    filer = report_filer(context, documents, report["cik"])
    label = f"{report['form']} accepted {report['accepted_at'].date().isoformat()}"
    client = research_model.client(context, ROLE)

    def run(window: Sequence[WindowPassage]) -> LinkExtraction:
        return client.run(LINK_TASK, link_render(filer, label, window))

    ordered = wanted.sort("passage")
    candidates = [
        WindowPassage(row["passage"], row["section"], row["heading"], row["text"])
        for row in ordered.iter_rows(named=True)
    ]
    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        per_window = list(pool.map(lambda window: extract(run, window), windows(candidates)))
    outputs = [output for window_outputs in per_window for output in window_outputs]
    links = [record for output in outputs for record in output.links]
    unnamed = [record for output in outputs for record in output.unnamed_dependencies]
    rows = [
        {
            "accession": accession,
            "model": _model(context),
            "passage": row["passage"],
            "passage_key": row["passage_key"],
            "output": LinkExtraction(
                links=[record for record in links if record.passage == row["passage"]],
                unnamed_dependencies=[
                    record for record in unnamed if record.passage == row["passage"]
                ],
            ).model_dump_json(),
        }
        for row in ordered.iter_rows(named=True)
    ]
    return pl.DataFrame(rows, schema=PREFILL_PASSAGES_SCHEMA)


def _classes(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    if not filing["needs_classification"]:
        return pl.DataFrame(schema=PREFILL_CLASSES_SCHEMA)
    text = classification_excerpt(
        [
            (description, "\n".join(block.text for block in blocks))
            for description, blocks in disclosure_blocks(context, accession)
        ]
    )
    filer = disclosure_filer(context, accession, filing["cik"])
    message = classification_render(
        filer, filing["form"], filing["accepted_at"].date().isoformat(), text
    )
    client = research_model.client(context, ROLE)
    if filing["form"] in SIX_K_FORMS:
        release: EarningsEvent = client.run(EARNINGS_EVENT_TASK, message)
        task, decision, quote = (
            EARNINGS_EVENT_TASK.name,
            release.releases_results_or_guidance,
            release.quote,
        )
    else:
        change: OfficerChange = client.run(OFFICER_CHANGE_TASK, message)
        task, decision, quote = OFFICER_CHANGE_TASK.name, change.officer_change, change.quote
    row = {
        "accession": accession,
        "model": _model(context),
        "task": task,
        "decision": decision,
        "quote": quote,
    }
    return pl.DataFrame([row], schema=PREFILL_CLASSES_SCHEMA)


def _cards(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    documents = disclosure_blocks(context, accession)
    accepted = filing["accepted_at"].date().isoformat()
    client = research_model.client(context, ROLE)

    def run(window: Sequence[tuple[str, str]]) -> ShockStatements:
        message = statements_render(
            filing["form"], filing["items"] or [], accepted, window_text(window)
        )
        return client.run(STATEMENT_TASK, message)

    grouped = statement_windows(narrative(documents))
    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        per_window = list(pool.map(lambda window: split_statements(run, window), grouped))
    statements: list[dict[str, Any]] = [
        statement.model_dump()
        for results in per_window
        for _, output in results
        for statement in output.statements
    ]
    release_kind = kind_quote = None
    if filing["event_class"] == "earnings" or filing["form"] in SIX_K_FORMS:
        figures: ReportedFigures = client.run(
            FIGURES_TASK, figures_render(filing["form"], accepted, figures_excerpt(documents))
        )
        release_kind, kind_quote = figures.release_kind, figures.kind_quote
    row = {
        "accession": accession,
        "model": _model(context),
        "statements": json.dumps(statements),
        "release_kind": release_kind,
        "kind_quote": kind_quote,
    }
    return pl.DataFrame([row], schema=PREFILL_CARDS_SCHEMA)


def _disclosure_reads(context: Context, accession: str) -> dict[str, Read]:
    return {
        "gold_sample": _sample_rows(accession),
        "disclosures": disclosure_row(context, accession),
        "disclosure_documents": [accession],
    }


PREFILL_PASSAGES = Step(
    name="prefill_passages",
    version="1",
    compute=_passages,
    partitions=lambda context: _items(context, ("annual_reports",)),
    inputs=("gold_sample", "annual_report_passages", "annual_report_documents"),
    reads=lambda _, accession: {
        "gold_sample": _sample_rows(accession),
        "annual_report_passages": [accession],
        "annual_report_documents": [accession],
    },
    parameters=research_model.step_parameters(LINK_TASK, role=ROLE),
    checks=(
        checks.schema(PREFILL_PASSAGES_SCHEMA),
        checks.not_null("accession", "passage", "passage_key", "output"),
        checks.unique("accession", "passage"),
    ),
)

PREFILL_CLASSES = Step(
    name="prefill_classes",
    version="1",
    compute=_classes,
    partitions=lambda context: _items(context, CLASSIFIED),
    inputs=("gold_sample", "disclosures", "disclosure_documents"),
    reads=_disclosure_reads,
    parameters=research_model.step_parameters(EARNINGS_EVENT_TASK, OFFICER_CHANGE_TASK, role=ROLE),
    checks=(checks.schema(PREFILL_CLASSES_SCHEMA), checks.not_null("accession", "task")),
)

PREFILL_CARDS = Step(
    name="prefill_cards",
    version="1",
    compute=_cards,
    partitions=lambda context: _items(context, ("shock_cards",)),
    inputs=("gold_sample", "disclosures", "disclosure_documents"),
    reads=_disclosure_reads,
    parameters=research_model.step_parameters(STATEMENT_TASK, FIGURES_TASK, role=ROLE),
    checks=(checks.schema(PREFILL_CARDS_SCHEMA), checks.not_null("accession", "statements")),
)

STEPS = (PREFILL_PASSAGES, PREFILL_CLASSES, PREFILL_CARDS)
