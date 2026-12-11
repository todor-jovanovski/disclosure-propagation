"""Shock statements' counterparties resolved, and Shock cards assembled per Event (spec 6.2-6.3).

Each counterparty name that a disclosure's verified statements give is resolved once, as of the
disclosure's acceptance, by the Resolver and the entity-resolution task, from the masked quotes that
use it; the Source is never a candidate, and a name that is a placeholder ("[Company]") is the
Source itself and is dropped. A Shock card holds an Event's verified statements with their Novelty
and resolved counterparties, and the Event's Release kind.
"""

from collections import defaultdict
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.entities import normalize_name
from disprop.pipeline import Context, Step
from disprop.resolution import RESOLUTION_TASK, CandidateCompany, chosen, render
from disprop.steps.disclosures import disclosure, disclosure_lookup, disclosure_row
from disprop.steps.events import event_disclosure_accessions
from disprop.steps.novelty import event_kinds
from disprop.steps.resolution import build_resolver, candidate_reads, describe_candidates

STATEMENT_COUNTERPARTIES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "statement": pl.Int32(),
    "name": pl.String(),
    "role": pl.String(),
    # The normalized name, which identifies an External entity.
    "counterparty_key": pl.String(),
    "counterparty_cik": pl.Int64(),
    # chosen, none (the model chose no candidate) or no_candidates.
    "resolution": pl.String(),
    "candidates": pl.UInt32(),
    "match": pl.String(),
}

SHOCK_CARDS_SCHEMA: dict[str, pl.DataType] = {
    "event_id": pl.String(),
    "cik": pl.Int64(),
    "event_class": pl.String(),
    # The strongest verified Release kind of the Event's disclosures; null when none is known.
    "release_kind": pl.String(),
    "day0": pl.Date(),
    "window_end": pl.Date(),
    "filing_lag": pl.Int32(),
    "first_accepted_at": pl.Datetime("us", "UTC"),
    # The statement's disclosure and its Knowledge time.
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "statement": pl.Int32(),
    "channel": pl.String(),
    "subject": pl.String(),
    "quantity_direction": pl.String(),
    "tone": pl.String(),
    "scope": pl.String(),
    "timing": pl.String(),
    "magnitude": pl.String(),
    "stated_change": pl.String(),
    "control_subtype": pl.String(),
    "novelty": pl.String(),
    "quote": pl.String(),
    "counterparties": pl.List(
        pl.Struct({"name": pl.String(), "role": pl.String(), "key": pl.String(), "cik": pl.Int64()})
    ),
}

# A name that masking wrote is the Source itself.
_PLACEHOLDER = ("[Company]", "[Brand", "[Ticker]")


@dataclass(frozen=True)
class NamedCounterparty:
    """A counterparty name of one disclosure: its spelling and the quotes that use it."""

    key: str
    name: str
    quotes: list[tuple[int, str]]


def named_counterparties(statements: pl.DataFrame) -> list[NamedCounterparty]:
    """Each distinct counterparty of a disclosure's statements, by normalized name."""
    quotes: dict[str, list[tuple[int, str]]] = defaultdict(list)
    spelling: dict[str, str] = {}
    for row in statements.sort("statement").iter_rows(named=True):
        for party in row["counterparties"]:
            name = party["name"]
            key = normalize_name(name)
            if not key or any(marker in name for marker in _PLACEHOLDER):
                continue
            spelling.setdefault(key, name)
            if all(number != row["statement"] for number, _ in quotes[key]):
                quotes[key].append((row["statement"], row["quote"]))
    return [NamedCounterparty(key, spelling[key], quotes[key]) for key in sorted(quotes)]


def _statement_counterparties(context: Context, accession: str) -> pl.DataFrame:
    statements = context.tables.read("shock_statements", [accession]).filter(
        pl.col("quote_verified"), pl.col("counterparties_found")
    )
    named = named_counterparties(statements)
    if not named:
        return pl.DataFrame(schema=STATEMENT_COUNTERPARTIES_SCHEMA)
    filing = disclosure(context, accession)
    moment: datetime = filing["accepted_at"]
    resolver = context.shared(
        "resolver", ["aliases"], lambda: build_resolver(context.tables.read("aliases"))
    )
    offered = {
        party.key: candidates
        for party in named
        if (
            candidates := [
                candidate
                for candidate in resolver.candidates(party.name, moment)
                if candidate.cik != filing["cik"]
            ]
        )
    }
    offers = describe_candidates(context, offered, moment) if offered else {}
    client = research_model.client(context)
    label = f"{filing['form']} accepted {moment.date()}"

    def resolve(party: NamedCounterparty) -> tuple[str, dict[str, Any]]:
        companies: Sequence[CandidateCompany] = offers.get(party.key, [])
        if not companies:
            return party.key, {"resolution": "no_candidates", "candidates": 0}
        message = render("[Company]", label, party.name, party.quotes, companies)
        choice = chosen(client.run(RESOLUTION_TASK, message), companies)
        if choice is None:
            return party.key, {"resolution": "none", "candidates": len(companies)}
        return party.key, {
            "resolution": "chosen",
            "candidates": len(companies),
            "counterparty_cik": choice.cik,
            "match": choice.match,
        }

    with ThreadPoolExecutor(max_workers=context.settings.llm_concurrency) as pool:
        resolved = dict(pool.map(resolve, named))
    rows = [
        {
            "cik": filing["cik"],
            "accession": accession,
            "accepted_at": moment,
            "statement": row["statement"],
            "name": party["name"],
            "role": party["role"],
            "counterparty_key": normalize_name(party["name"]),
            "counterparty_cik": None,
            "match": None,
            **resolved[normalize_name(party["name"])],
        }
        for row in statements.iter_rows(named=True)
        for party in row["counterparties"]
        if normalize_name(party["name"]) in resolved
    ]
    return pl.DataFrame(rows, schema=STATEMENT_COUNTERPARTIES_SCHEMA).sort(
        "statement", "counterparty_key", "role"
    )


def _existing(context: Context, dataset: str, partitions: Sequence[str]) -> list[str]:
    available = set(context.tables.partitions(dataset))
    return [partition for partition in partitions if partition in available]


def assemble_cards(
    events: pl.DataFrame,
    statements: pl.DataFrame,
    novelty: pl.DataFrame,
    counterparties: pl.DataFrame,
    kinds: dict[str, str],
) -> pl.DataFrame:
    """One row per verified statement of each Event, with its Novelty and counterparties."""
    members = events.select(
        "event_id",
        pl.col("accessions").alias("accession"),
        "cik",
        "event_class",
        "day0",
        "window_end",
        "filing_lag",
        "first_accepted_at",
    ).explode("accession")
    resolved = counterparties.group_by("accession", "statement").agg(
        pl.struct(
            pl.col("name"),
            pl.col("role"),
            pl.col("counterparty_key").alias("key"),
            pl.col("counterparty_cik").alias("cik"),
        ).alias("counterparties")
    )
    cards = (
        statements.filter(pl.col("quote_verified"))
        .drop("cik", "counterparties")
        .join(members, on="accession")
        .join(
            novelty.select("accession", "statement", "novelty"),
            on=["accession", "statement"],
            how="left",
        )
        .join(resolved, on=["accession", "statement"], how="left")
        .with_columns(
            pl.col("event_id").replace_strict(kinds, default=None).alias("release_kind"),
            pl.col("counterparties").fill_null(pl.lit([], SHOCK_CARDS_SCHEMA["counterparties"])),
        )
    )
    return (
        cards.select(SHOCK_CARDS_SCHEMA.keys())
        .cast(pl.Schema(SHOCK_CARDS_SCHEMA))
        .sort("first_accepted_at", "event_id", "accession", "statement")
    )


def _shock_cards(context: Context, corpus: str) -> pl.DataFrame:
    events = context.tables.read("events", [corpus])
    accessions = events.get_column("accessions").explode().to_list()
    with_statements = _existing(context, "shock_statements", accessions)
    if not with_statements:
        return pl.DataFrame(schema=SHOCK_CARDS_SCHEMA)
    statements = context.tables.read("shock_statements", with_statements)
    judged = _existing(context, "novelty", events.get_column("event_id").to_list())
    missing = events.filter(
        pl.col("accessions").list.eval(pl.element().is_in(with_statements)).list.any(),
        ~pl.col("event_id").is_in(judged),
    )
    if missing.height:
        raise RuntimeError(f"{missing.height} Events lack Novelty; run the novelty step first")
    novelty = context.tables.read("novelty", judged)
    resolved = _existing(context, "statement_counterparties", with_statements)
    counterparties = (
        context.tables.read("statement_counterparties", resolved)
        if resolved
        else pl.DataFrame(schema=STATEMENT_COUNTERPARTIES_SCHEMA)
    )
    kinds_read = _existing(context, "release_kinds", accessions)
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
    return assemble_cards(
        events, statements, novelty, counterparties, event_kinds(events, release_kinds)
    )


STATEMENT_COUNTERPARTIES = Step(
    name="statement_counterparties",
    version="2",
    compute=_statement_counterparties,
    partitions=lambda context: event_disclosure_accessions(context),
    inputs=(
        "shock_statements",
        "disclosures",
        "aliases",
        "sic_history",
        "sic_descriptions",
        "universe",
    ),
    reads=lambda context, accession: {
        "shock_statements": [accession],
        "disclosures": disclosure_row(context, accession),
        **candidate_reads(disclosure_lookup(context)[accession]["accepted_at"]),
    },
    parameters=research_model.step_parameters(RESOLUTION_TASK),
    checks=(
        checks.schema(STATEMENT_COUNTERPARTIES_SCHEMA),
        checks.not_null("accession", "statement", "name", "counterparty_key", "resolution"),
    ),
)

SHOCK_CARDS = Step(
    name="shock_cards",
    version="1",
    compute=_shock_cards,
    partitions=lambda context: [context.settings.corpus],
    inputs=("events", "shock_statements", "novelty", "statement_counterparties", "release_kinds"),
    reads=lambda _, corpus: {"events": [corpus]},
    checks=(
        checks.schema(SHOCK_CARDS_SCHEMA),
        checks.not_null("event_id", "accession", "statement", "channel", "quote"),
        checks.unique("accession", "statement"),
    ),
)

STEPS = (STATEMENT_COUNTERPARTIES, SHOCK_CARDS)
