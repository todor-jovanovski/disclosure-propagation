"""Novelty of each Event's Shock statements against the Source's earlier ones (spec 6.2-6.3).

An Event's Release kind is the strongest verified kind among its disclosures: a scheduled release,
then a preliminary release, then an update. The earlier statements of an Event are the Source's
verified statements from its Events since and including its previous scheduled release, within
the longest span, of disclosures accepted before the Event: a late filing that joined an earlier
Event after this one began is not compared. One call per Channel compares them with the Event's
own.
"""

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.novelty import MAX_SPAN_DAYS, NOVELTY_TASK, Judged, Statement, judged, render
from disprop.pipeline import Context, Step

NOVELTY_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "event_id": pl.String(),
    "accession": pl.String(),
    "statement": pl.Int32(),
    "channel": pl.String(),
    # new, changed or reiterated; changed and reiterated only with a valid earlier statement.
    "novelty": pl.String(),
    "model_novelty": pl.String(),
    "matched_accession": pl.String(),
    "matched_statement": pl.Int32(),
    # How many earlier statements of the Channel were compared; none means new without a call.
    "earlier_statements": pl.Int32(),
}

KIND_STRENGTH = {"scheduled_release": 0, "preliminary_release": 1, "update": 2}


def event_kinds(events: pl.DataFrame, release_kinds: pl.DataFrame) -> dict[str, str]:
    """Each Event's Release kind: the strongest verified kind among its disclosures."""
    verified = release_kinds.filter(pl.col("kind_verified")).select("accession", "release_kind")
    members = events.select("event_id", "accessions").explode("accessions")
    joined = members.join(verified, left_on="accessions", right_on="accession")
    kinds: dict[str, str] = {}
    for row in joined.iter_rows(named=True):
        current = kinds.get(row["event_id"])
        if current is None or KIND_STRENGTH[row["release_kind"]] < KIND_STRENGTH[current]:
            kinds[row["event_id"]] = row["release_kind"]
    return kinds


def span(source_events: pl.DataFrame, kinds: dict[str, str], event: dict[str, Any]) -> pl.DataFrame:
    """The Source's earlier Events whose statements an Event's are compared with."""
    moment = event["first_accepted_at"]
    earlier = source_events.filter(
        pl.col("first_accepted_at") < moment,
        pl.col("first_accepted_at") >= moment - timedelta(days=MAX_SPAN_DAYS),
    )
    scheduled = earlier.filter(
        pl.col("event_id").is_in(
            [event_id for event_id, kind in kinds.items() if kind == "scheduled_release"]
        )
    )
    if scheduled.height:
        start = scheduled.get_column("first_accepted_at").max()
        earlier = earlier.filter(pl.col("first_accepted_at") >= start)
    return earlier.sort("first_accepted_at")


def _existing(context: Context, dataset: str, accessions: Sequence[str]) -> list[str]:
    available = set(context.tables.partitions(dataset))
    return [accession for accession in accessions if accession in available]


def _statements(
    context: Context, accessions: Sequence[str], before: datetime | None = None
) -> list[Statement]:
    """The verified statements of these disclosures, only those accepted before a moment if set."""
    present = _existing(context, "shock_statements", accessions)
    if not present:
        return []
    frame = context.tables.read("shock_statements", present).filter(pl.col("quote_verified"))
    if before is not None:
        frame = frame.filter(pl.col("accepted_at") < before)
    frame = frame.sort("accepted_at", "accession", "statement")
    return [
        Statement(
            accession=row["accession"],
            number=row["statement"],
            accepted=row["accepted_at"].date(),
            channel=row["channel"],
            subject=row["subject"],
            quantity_direction=row["quantity_direction"],
            stated_change=row["stated_change"],
            quote=row["quote"],
        )
        for row in frame.iter_rows(named=True)
    ]


def _context_for(context: Context, event_id: str) -> tuple[dict[str, Any], pl.DataFrame, list[str]]:
    """The Event, its span of earlier Events, and the release_kinds partitions read."""
    events = context.tables.read("events", [context.settings.corpus])
    event = events.filter(pl.col("event_id") == event_id).row(0, named=True)
    source_events = events.filter(pl.col("cik") == event["cik"])
    members = source_events.get_column("accessions").explode().to_list()
    kinds_read = _existing(context, "release_kinds", members)
    release_kinds = (
        context.tables.read("release_kinds", kinds_read)
        if kinds_read
        else pl.DataFrame(
            schema={
                "accession": pl.String(),
                "release_kind": pl.String(),
                "kind_verified": pl.Boolean(),
            }
        )
    )
    kinds = event_kinds(source_events, release_kinds)
    return event, span(source_events, kinds, event), kinds_read


def _novelty(context: Context, event_id: str) -> pl.DataFrame:
    event, earlier_events, _ = _context_for(context, event_id)
    current = _statements(context, event["accessions"])
    earlier = _statements(
        context,
        earlier_events.get_column("accessions").explode().to_list(),
        before=event["first_accepted_at"],
    )
    client = research_model.client(context)

    def judge(channel: str) -> tuple[list[Judged], int]:
        now = [statement for statement in current if statement.channel == channel]
        before = [statement for statement in earlier if statement.channel == channel]
        if not before:
            return [Judged(statement, None, None, "new") for statement in now], 0
        output = client.run(NOVELTY_TASK, render(channel, before, now))
        return judged(before, now, output.judgments), len(before)

    channels = sorted({statement.channel for statement in current})
    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        results = list(pool.map(judge, channels))
    rows = [
        {
            "cik": event["cik"],
            "event_id": event_id,
            "accession": result.statement.accession,
            "statement": result.statement.number,
            "channel": result.statement.channel,
            "novelty": result.novelty,
            "model_novelty": result.model_novelty,
            "matched_accession": result.matched.accession if result.matched else None,
            "matched_statement": result.matched.number if result.matched else None,
            "earlier_statements": compared,
        }
        for judged_statements, compared in results
        for result in judged_statements
    ]
    return pl.DataFrame(rows, schema=NOVELTY_SCHEMA).sort("accession", "statement")


def _reads(context: Context, event_id: str) -> dict[str, list[str]]:
    event, earlier_events, kinds_read = _context_for(context, event_id)
    statements = (
        list(event["accessions"]) + earlier_events.get_column("accessions").explode().to_list()
    )
    return {
        "events": [context.settings.corpus],
        "release_kinds": kinds_read,
        "shock_statements": _existing(context, "shock_statements", statements),
    }


def _event_ids(context: Context) -> list[str]:
    return context.tables.read("events", [context.settings.corpus]).get_column("event_id").to_list()


NOVELTY = Step(
    name="novelty",
    version="1",
    compute=_novelty,
    partitions=_event_ids,
    inputs=("events", "release_kinds", "shock_statements"),
    reads=_reads,
    parameters=research_model.step_parameters(NOVELTY_TASK),
    checks=(
        checks.schema(NOVELTY_SCHEMA),
        checks.not_null("event_id", "accession", "statement", "novelty"),
        checks.unique("accession", "statement"),
    ),
)

STEPS = (NOVELTY,)
