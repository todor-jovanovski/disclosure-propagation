"""Link records and Unnamed dependencies extracted from candidate passages (spec 5.3).

The Research model reads each annual report's candidate passages in windows of consecutive
passages, several windows at once when the server batches requests. Its outputs are cached by
model, weights, runtime, prompt version and input, so the two datasets read the same calls, and a
rerun repeats only the calls that failed.
"""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import polars as pl

from disprop import checks
from disprop.extraction import (
    LINK_TASK,
    LinkExtraction,
    WindowPassage,
    extract,
    names_in,
    render,
    verified,
    windows,
)
from disprop.http import HttpClient
from disprop.llm import LlmCache, LlmClient, ModelConfig
from disprop.pipeline import Context, Step
from disprop.steps.annual_reports import _report_accessions, filer_names

# A call generates at most the task's budget, minutes on a GPU even behind a queue of concurrent
# calls; few retries, because a server that stays unreachable stops the run (see LlmClient).
LLM_TIMEOUT_SECONDS = 900.0
LLM_RETRIES = 2

LINK_RECORDS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "passage": pl.Int32(),
    "counterparty": pl.String(),
    "role": pl.String(),
    "flow": pl.String(),
    "revenue_share": pl.Float64(),
    "supplier_dependency": pl.String(),
    "customer_dependency": pl.String(),
    "specificity": pl.String(),
    "prominence": pl.String(),
    "quote": pl.String(),
    # A Verified quote, and the counterparty's name as written in the passage.
    "quote_verified": pl.Boolean(),
    "name_found": pl.Boolean(),
}

UNNAMED_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "passage": pl.Int32(),
    "role": pl.String(),
    "label": pl.String(),
    "share": pl.Float64(),
    "share_of": pl.String(),
    "quote": pl.String(),
    "quote_verified": pl.Boolean(),
}


def model_config(context: Context) -> ModelConfig:
    settings = context.settings
    if not (
        settings.llm_base_url
        and settings.llm_model
        and settings.llm_revision
        and settings.llm_runtime
    ):
        raise RuntimeError(
            "set DISPROP_LLM_BASE_URL, DISPROP_LLM_MODEL, DISPROP_LLM_REVISION and "
            "DISPROP_LLM_RUNTIME in .env"
        )
    return ModelConfig(
        base_url=settings.llm_base_url,
        model=settings.llm_model,
        revision=settings.llm_revision,
        runtime=settings.llm_runtime,
        extra=settings.llm_extra,
    )


def _parameters(context: Context) -> dict[str, object]:
    config = model_config(context)
    return {
        "task": f"{LINK_TASK.name}/{LINK_TASK.version}",
        "model": config.model,
        "revision": config.revision,
        "runtime": config.runtime,
        "extra": dict(config.extra),
    }


def _client(context: Context) -> LlmClient:
    def build() -> LlmClient:
        http = HttpClient(
            user_agent="disprop", limits={}, timeout=LLM_TIMEOUT_SECONDS, max_retries=LLM_RETRIES
        )
        return LlmClient(http, model_config(context), LlmCache(context.settings.llm_cache))

    return context.shared("llm_client", [], build)


def extractions(
    context: Context, accession: str
) -> tuple[dict[str, Any], dict[int, str], list[LinkExtraction]]:
    """The report's metadata, its candidate passages by number, and one extraction per window."""
    passages = context.tables.read("annual_report_passages", [accession]).filter("selected")
    documents = context.tables.read("annual_report_documents", [accession])
    if passages.is_empty():
        return {}, {}, []
    report = passages.row(0, named=True)
    filer = filer_names(context, documents, report["cik"])[0]
    candidates = [
        WindowPassage(row["passage"], row["section"], row["heading"], row["text"])
        for row in passages.sort("passage").iter_rows(named=True)
    ]
    client = _client(context)
    label = f"{report['form']} accepted {report['accepted_at'].date().isoformat()}"

    def run(window: Sequence[WindowPassage]) -> LinkExtraction:
        return client.run(LINK_TASK, render(filer, label, window))

    # A failed window re-raises here only after the other windows' calls are done and cached.
    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        per_window = list(pool.map(lambda window: extract(run, window), windows(candidates)))
    outputs = [output for window_outputs in per_window for output in window_outputs]
    return report, {passage.number: passage.text for passage in candidates}, outputs


def _link_records(context: Context, accession: str) -> pl.DataFrame:
    report, texts, outputs = extractions(context, accession)
    rows = [
        {
            "cik": report["cik"],
            "accession": accession,
            "accepted_at": report["accepted_at"],
            **record.model_dump(),
            "quote_verified": verified(record.quote, texts.get(record.passage, "")),
            "name_found": names_in(record.counterparty, texts.get(record.passage, "")),
        }
        for output in outputs
        for record in output.links
    ]
    return pl.DataFrame(rows, schema=LINK_RECORDS_SCHEMA)


def _unnamed_dependencies(context: Context, accession: str) -> pl.DataFrame:
    report, texts, outputs = extractions(context, accession)
    rows = [
        {
            "cik": report["cik"],
            "accession": accession,
            "accepted_at": report["accepted_at"],
            **record.model_dump(),
            "quote_verified": verified(record.quote, texts.get(record.passage, "")),
        }
        for output in outputs
        for record in output.unnamed_dependencies
    ]
    return pl.DataFrame(rows, schema=UNNAMED_SCHEMA)


def _reads(_: Context, accession: str) -> dict[str, list[str]]:
    return {"annual_report_passages": [accession], "annual_report_documents": [accession]}


LINK_RECORDS = Step(
    name="link_records",
    version="2",
    compute=_link_records,
    partitions=_report_accessions,
    inputs=("annual_report_passages", "annual_report_documents", "companies"),
    reads=_reads,
    parameters=_parameters,
    checks=(
        checks.schema(LINK_RECORDS_SCHEMA),
        checks.not_null("accession", "passage", "counterparty", "role", "quote"),
    ),
)

UNNAMED_DEPENDENCIES = Step(
    name="unnamed_dependencies",
    version="2",
    compute=_unnamed_dependencies,
    partitions=_report_accessions,
    inputs=("annual_report_passages", "annual_report_documents", "companies"),
    reads=_reads,
    parameters=_parameters,
    checks=(
        checks.schema(UNNAMED_SCHEMA),
        checks.not_null("accession", "passage", "role", "quote"),
    ),
)

STEPS = (LINK_RECORDS, UNNAMED_DEPENDENCIES)
