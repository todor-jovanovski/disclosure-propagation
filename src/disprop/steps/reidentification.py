"""How often the Research model recognizes a Source through Masking, on a sample of the Event
disclosures (`disprop.reidentification`)."""

import polars as pl

from disprop import checks, research_model
from disprop.pipeline import Context, Read, Step
from disprop.reidentification import REIDENTIFICATION_TASK, Guess, recognizes, sampled
from disprop.statements import narrative, render, window_text, windows
from disprop.steps.disclosures import disclosure, disclosure_blocks
from disprop.steps.events import event_disclosure_accessions
from disprop.steps.figures import masked_disclosure_reads
from disprop.steps.masking import source_mask

REIDENTIFICATIONS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "clue": pl.String(),
    "company": pl.String(),
    "ticker": pl.String(),
    # Whether the guess names the Source by any of its names, acronyms or tickers of any date.
    "reidentified": pl.Boolean(),
}
_NAME_KINDS = ("name", "short_name", "acronym")


def _accessions(context: Context) -> list[str]:
    return [one for one in event_disclosure_accessions(context) if sampled(one)]


def _reidentifications(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    grouped = windows(narrative(disclosure_blocks(context, accession)))
    if not grouped:
        return pl.DataFrame(schema=REIDENTIFICATIONS_SCHEMA)
    mask = source_mask(context, filing["cik"], filing["accepted_at"])
    accepted = filing["accepted_at"].date().isoformat()
    message = render(filing["form"], filing["items"] or [], accepted, mask(window_text(grouped[0])))
    guess: Guess = research_model.client(context).run(REIDENTIFICATION_TASK, message)
    # Recognition is judged by every name the Source ever had: a later one shows memory too.
    aliases = context.tables.read("aliases").filter(pl.col("cik") == filing["cik"])
    names = aliases.filter(pl.col("kind").is_in(_NAME_KINDS)).get_column("key").to_list()
    tickers = aliases.filter(pl.col("kind") == "ticker").get_column("name").to_list()
    row = {
        "cik": filing["cik"],
        "accession": accession,
        "accepted_at": filing["accepted_at"],
        **guess.model_dump(),
        "reidentified": recognizes(guess, names, tickers),
    }
    return pl.DataFrame([row], schema=REIDENTIFICATIONS_SCHEMA)


def _reads(context: Context, accession: str) -> dict[str, Read]:
    """What the masked text reads, and the aliases whole, so a renamed Source is judged again; the
    model's answer comes from the cache then."""
    reads = masked_disclosure_reads(context, accession)
    return {dataset: read for dataset, read in reads.items() if dataset != "aliases"}


REIDENTIFICATIONS = Step(
    name="reidentifications",
    version="1",
    compute=_reidentifications,
    partitions=_accessions,
    inputs=(
        "disclosures",
        "disclosure_classes",
        "disclosure_documents",
        "aliases",
        "annual_reports",
        "brand_names",
    ),
    reads=_reads,
    parameters=research_model.step_parameters(REIDENTIFICATION_TASK),
    concurrent=True,
    checks=(
        checks.schema(REIDENTIFICATIONS_SCHEMA),
        checks.not_null("accession", "reidentified"),
    ),
)

STEPS = (REIDENTIFICATIONS,)
