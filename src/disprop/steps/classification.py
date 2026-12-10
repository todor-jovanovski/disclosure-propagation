"""Event classifications of the disclosures that need one (spec 4.1 and 6.6).

A 6-K is an Earnings Event only if it releases new results for a completed period or new guidance,
and an 8-K whose only Event item is 5.02 is a Material Event only if it changes the CEO or CFO.
Disclosures that fail the keyword screen are not sent to the Research model; the others are
classified from the start of each of their documents, and a positive decision counts only when its
quote is found in what the model read.
"""

import polars as pl

from disprop import checks, research_model
from disprop.classification import (
    EARNINGS_EVENT_TASK,
    OFFICER_CHANGE_TASK,
    EarningsEvent,
    OfficerChange,
    excerpt,
    render,
)
from disprop.documents import document_blocks
from disprop.extraction import verified
from disprop.pipeline import Context, Step
from disprop.steps.disclosures import SIX_K_FORMS, _accessions

CLASSES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # earnings_event for a 6-K, officer_change for an 8-K.
    "task": pl.String(),
    "passed_screen": pl.Boolean(),
    # The model's decision and quote; null when the screen kept the filing from the model.
    "decision": pl.Boolean(),
    "quote": pl.String(),
    "quote_verified": pl.Boolean(),
    # Whether the disclosure is an Event of its class: a positive decision with a verified quote.
    "is_event": pl.Boolean(),
}


def classified(decision: bool | None, quote: str | None, text: str) -> tuple[bool, bool]:
    """Whether the quote is found in the text, and whether the disclosure is an Event."""
    found = bool(quote) and verified(quote or "", text)
    return found, bool(decision) and found


def _disclosure_classes(context: Context, accession: str) -> pl.DataFrame:
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    filing = disclosures.filter(pl.col("accession") == accession).row(0, named=True)
    if not filing["needs_classification"]:
        return pl.DataFrame(schema=CLASSES_SCHEMA)
    screens = context.tables.read("disclosure_screens", [accession])
    passed = bool(screens.get_column("passed").any()) if screens.height else False
    is_six_k = filing["form"] in SIX_K_FORMS
    row: dict[str, object] = {
        "cik": filing["cik"],
        "accession": accession,
        "form": filing["form"],
        "accepted_at": filing["accepted_at"],
        "task": EARNINGS_EVENT_TASK.name if is_six_k else OFFICER_CHANGE_TASK.name,
        "passed_screen": passed,
        "decision": None,
        "quote": None,
        "quote_verified": None,
        "is_event": False,
    }
    if passed:
        documents = context.tables.read("disclosure_documents", [accession]).sort("sequence")
        text = excerpt(
            [
                (
                    document["description"] or document["type"] or document["document"],
                    "\n".join(
                        block.text
                        for block in document_blocks(
                            context.raw.read_bytes(document["sha256"]), document["document"]
                        )
                    ),
                )
                for document in documents.iter_rows(named=True)
            ]
        )
        names = context.tables.read("companies").filter(pl.col("cik") == filing["cik"])
        filer = names.get_column("name").first() if names.height else str(filing["cik"])
        message = render(str(filer), filing["form"], filing["accepted_at"].date().isoformat(), text)
        client = research_model.client(context)
        if is_six_k:
            release: EarningsEvent = client.run(EARNINGS_EVENT_TASK, message)
            decision, quote = release.releases_results_or_guidance, release.quote
        else:
            change: OfficerChange = client.run(OFFICER_CHANGE_TASK, message)
            decision, quote = change.officer_change, change.quote
        found, is_event = classified(decision, quote, text)
        row.update(decision=decision, quote=quote, quote_verified=found, is_event=is_event)
    return pl.DataFrame([row], schema=CLASSES_SCHEMA)


DISCLOSURE_CLASSES = Step(
    name="disclosure_classes",
    version="2",
    compute=_disclosure_classes,
    partitions=_accessions,
    inputs=("disclosures", "disclosure_documents", "disclosure_screens", "companies"),
    reads=lambda _, accession: {
        "disclosure_documents": [accession],
        "disclosure_screens": [accession],
    },
    parameters=research_model.step_parameters(EARNINGS_EVENT_TASK, OFFICER_CHANGE_TASK),
    checks=(
        checks.schema(CLASSES_SCHEMA),
        checks.not_null("accession", "task", "passed_screen", "is_event"),
    ),
)

STEPS = (DISCLOSURE_CLASSES,)
