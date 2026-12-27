"""The language-model steps and what follows them, in dependency order, as one stage.

`disprop model run` computes them for a corpus, and the live forecasts' loop for the live one, so
both run the same steps (ADR-0017). Each step resumes from its current partitions and every call
from the cache, so a stage stopped at any point goes on where it was.
"""

import logging
from collections.abc import Callable, Sequence

from disprop.pipeline import RunFailedError, Runner

log = logging.getLogger(__name__)

# The documents of a corpus, which need no model.
DOCUMENT_STEPS = (
    "disclosures",
    "disclosure_documents",
    "disclosure_screens",
    "annual_reports",
    "annual_report_documents",
    "annual_report_blocks",
    "annual_report_subsidiaries",
    "aliases",
    "annual_report_passages",
)
DISCLOSURE_STEPS = (
    "brand_names",
    "disclosure_classes",
    "events",
    "release_kinds",
    "reported_figures",
    "guidance",
    "figure_checks",
    "surprise_measures",
    "guidance_changes",
    "shock_statements",
    "unmasked_quotes",
    "reidentifications",
    "novelty",
    "statement_counterparties",
    "shock_cards",
)
LINK_STEPS = (
    "link_records",
    "unnamed_dependencies",
    "resolved_link_records",
    "link_evidence",
    "delistings",
    "links",
)
# The forecasts' and the hypotheses' rows, which hold no outcome.
ROW_STEPS = ("event_features", "event_pairs", "event_content", "event_tone", "pair_features")
MODEL_STAGE = (*DISCLOSURE_STEPS, *LINK_STEPS, *ROW_STEPS)

# A step whose failed partitions are this few goes on after a second try: a filing the model
# cannot finish must not hold back tens of thousands of others. They are listed, and stay missing
# until they succeed.
TOLERATED = 0.002


class StageStoppedError(RuntimeError):
    """A step failed on too many partitions to go on."""


def run_stage(
    runner: Runner,
    steps: Sequence[str] = MODEL_STAGE,
    report: Callable[[str], None] = log.info,
) -> dict[str, list[str]]:
    """Run the steps in order; the partitions that failed twice, by step."""
    failed: dict[str, list[str]] = {}
    for name in steps:
        try:
            done = runner.run(name)
        except RunFailedError as error:
            report(f"{name}: {len(error.errors)} partitions failed, trying them again")
            try:
                done = runner.run(name, sorted(error.errors))
            except RunFailedError as again:
                total = len(list(runner.registry[name].partitions(runner.context)))
                if len(again.errors) > max(1, TOLERATED * total):
                    raise StageStoppedError(
                        f"{name}: {len(again.errors)} of {total} partitions failed: {again}"[:2000]
                    ) from again
                failed[name] = sorted(again.errors)
                report(f"{name}: {len(again.errors)} partitions still fail: {again}"[:1000])
                continue
        report(f"{name}: {len(done.computed)} computed, {len(done.skipped)} current")
    return failed
