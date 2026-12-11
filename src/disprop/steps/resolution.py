"""Link records with their counterparties resolved to companies or External entities (spec 5.4).

Only records whose quote is verified and whose counterparty's name appears in the passage count
(spec 5.3). Each counterparty name of a report is resolved once, as of the report's Knowledge time:
the Resolver's candidates are described by their name, industry, listing and size then, and the
Research model chooses among them. A record whose counterparty turns out to be the filer itself is a
self-link and is dropped.
"""

from collections import defaultdict
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.entities import Alias, Candidate, Resolver, normalize_name
from disprop.pipeline import Context, Read, Step
from disprop.resolution import (
    RESOLUTION_TASK,
    CandidateCompany,
    chosen,
    ranked,
    render,
)
from disprop.steps.aliases import aliases_as_of
from disprop.steps.annual_reports import (
    _report_accessions,
    annual_report,
    filer_name,
    report_lookup,
    report_row,
)
from disprop.steps.links import LINK_RECORDS_SCHEMA
from disprop.tables import Rows

# The Universe row that describes a candidate is its latest within this many days before a filing.
LISTING_LOOKBACK = timedelta(days=10)

_EXTRACTED = [name for name in LINK_RECORDS_SCHEMA if name not in ("quote_verified", "name_found")]
RESOLVED_SCHEMA: dict[str, pl.DataType] = {
    **{name: LINK_RECORDS_SCHEMA[name] for name in _EXTRACTED},
    # The normalized name, which identifies an External entity.
    "counterparty_key": pl.String(),
    "counterparty_cik": pl.Int64(),
    # chosen, none (the model chose no candidate) or no_candidates.
    "resolution": pl.String(),
    "candidates": pl.UInt32(),
    # How the chosen candidate matched: exact, alias or fuzzy.
    "match": pl.String(),
}


def build_resolver(aliases: pl.DataFrame) -> Resolver:
    return Resolver(
        Alias(
            row["cik"],
            row["name"],
            row["key"],
            row["kind"],
            row["valid_from"],
            row["valid_to"],
            row["known_at"],
        )
        for row in aliases.iter_rows(named=True)
    )


def names_at(aliases: pl.DataFrame, ciks: list[int], moment: datetime) -> dict[int, str]:
    """Each company's name valid at the moment, from its dated names."""
    valid = aliases.filter(
        pl.col("cik").is_in(ciks),
        pl.col("kind") == "name",
        pl.col("valid_from").is_null() | (pl.col("valid_from") <= moment),
        pl.col("valid_to").is_null() | (pl.col("valid_to") >= moment),
    )
    # On a rename day both names are valid; the one it took is its name.
    latest = valid.sort("valid_from", nulls_last=False).unique("cik", keep="last")
    return dict(latest.select("cik", "name").iter_rows())


def _industries_then(moment: datetime) -> Rows:
    return Rows.of(known="known_at", at=moment, columns=["cik", "sic"])


def _listings_then(moment: datetime) -> Rows:
    return Rows.of(
        known="session",
        at=moment.date(),
        since=(moment - LISTING_LOOKBACK).date(),
        columns=["session", "cik", "symbol", "market_cap", "in_universe"],
    )


def candidate_reads(moment: datetime) -> dict[str, Read]:
    """What describing candidates as of a moment reads: every company's data as known then.

    The Resolver reads every alias known then, and its candidates are known only once it ran.
    """
    return {
        "aliases": aliases_as_of(moment),
        "sic_history": _industries_then(moment),
        "sic_descriptions": None,
        "universe": _listings_then(moment),
    }


def describe_candidates(
    context: Context, offered: Mapping[str, list[Candidate]], moment: datetime
) -> dict[str, list[CandidateCompany]]:
    """Each mention's candidates as of the moment: name, industry, listing and size, ranked."""
    ciks = sorted({candidate.cik for candidates in offered.values() for candidate in candidates})
    names = names_at(context.tables.select("aliases", aliases_as_of(moment)), ciks, moment)
    industries = _industries(context, ciks, moment)
    listed = (
        context.tables.select("universe", _listings_then(moment))
        .filter(
            pl.col("cik").is_in(ciks),
            pl.col("in_universe"),
            pl.col("session") < moment.date(),
        )
        .sort("session")
        .group_by("cik")
        .agg(pl.col("symbol").last(), pl.col("market_cap").last())
    )
    listing = {cik: (symbol, cap) for cik, symbol, cap in listed.iter_rows()}

    def company(candidate: Candidate) -> CandidateCompany:
        symbol, cap = listing.get(candidate.cik, (None, None))
        return CandidateCompany(
            cik=candidate.cik,
            name=names.get(candidate.cik, candidate.alias),
            alias=candidate.alias,
            alias_kind=candidate.kind,
            match=candidate.match,
            industry=industries.get(candidate.cik),
            symbol=symbol,
            market_cap=cap,
        )

    return {
        key: ranked([company(candidate) for candidate in candidates])
        for key, candidates in offered.items()
    }


def _industries(context: Context, ciks: list[int], moment: datetime) -> dict[int, str]:
    """Each company's SIC industry as of the moment, by SEC's description of the code."""
    labels = context.shared(
        "sic_descriptions",
        ["sic_descriptions"],
        lambda: dict(context.tables.read("sic_descriptions").select("sic", "description").rows()),
    )
    known = (
        context.tables.select("sic_history", _industries_then(moment))
        .filter(pl.col("cik").is_in(ciks))
        .sort("known_at")
        .group_by("cik")
        .agg(pl.col("sic").last())
    )
    return {cik: labels[sic] for cik, sic in known.iter_rows() if sic in labels}


@dataclass(frozen=True)
class Mention:
    """A counterparty name of one report: its spelling and the passages that use it."""

    key: str
    name: str
    passages: list[int]


def mentions(records: pl.DataFrame) -> list[Mention]:
    """Each distinct counterparty of a report's records, by normalized name."""
    passages: dict[str, list[int]] = defaultdict(list)
    spelling: dict[str, str] = {}
    for name, passage in records.sort("passage").select("counterparty", "passage").iter_rows():
        key = normalize_name(name)
        if not key:
            continue
        spelling.setdefault(key, name)
        if passage not in passages[key]:
            passages[key].append(passage)
    return [Mention(key, spelling[key], passages[key]) for key in sorted(passages)]


Choose = Callable[[Mention, list[CandidateCompany]], CandidateCompany | None]


def resolve_records(
    records: pl.DataFrame,
    offers: Mapping[str, list[CandidateCompany]],
    choose: Choose,
    concurrency: int = 1,
) -> pl.DataFrame:
    """A report's verified records with their counterparties resolved, self-links dropped.

    `offers` holds each mention's described candidates by key, and `choose` asks the model.
    """
    found = mentions(records)

    def resolve(mention: Mention) -> tuple[str, dict[str, Any]]:
        companies = offers.get(mention.key)
        if not companies:
            return mention.key, {"resolution": "no_candidates", "candidates": 0}
        choice = choose(mention, companies)
        if choice is None:
            return mention.key, {"resolution": "none", "candidates": len(companies)}
        return mention.key, {
            "resolution": "chosen",
            "candidates": len(companies),
            "counterparty_cik": choice.cik,
            "match": choice.match,
        }

    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        resolved = dict(pool.map(resolve, found))
    rows = []
    for row in records.iter_rows(named=True):
        resolution = resolved.get(normalize_name(row["counterparty"]))
        if resolution is None or resolution.get("counterparty_cik") == row["cik"]:
            continue
        rows.append(
            {
                **{name: row[name] for name in _EXTRACTED},
                "counterparty_key": normalize_name(row["counterparty"]),
                "counterparty_cik": None,
                "match": None,
                **resolution,
            }
        )
    return pl.DataFrame(rows, schema=RESOLVED_SCHEMA).sort("passage", "counterparty_key", "role")


def _resolved_link_records(context: Context, accession: str) -> pl.DataFrame:
    records = context.tables.read("link_records", [accession]).filter(
        "quote_verified", "name_found"
    )
    if records.is_empty():
        return pl.DataFrame(schema=RESOLVED_SCHEMA)
    report = annual_report(context, accession)
    moment: datetime = report["accepted_at"]
    documents = context.tables.read("annual_report_documents", [accession])
    filer = filer_name(context, documents, report["cik"])
    label = f"{report['form']} accepted {moment.date()}"
    texts = dict(
        context.tables.read("annual_report_passages", [accession])
        .select("passage", "text")
        .iter_rows()
    )
    resolver = context.shared(
        "resolver", ["aliases"], lambda: build_resolver(context.tables.read("aliases"))
    )
    # Candidates are looked up and described first; only the model's calls run concurrently.
    offered = {
        mention.key: candidates
        for mention in mentions(records)
        if (candidates := resolver.candidates(mention.name, moment))
    }
    offers = describe_candidates(context, offered, moment) if offered else {}
    client = research_model.client(context)

    def choose(mention: Mention, companies: list[CandidateCompany]) -> CandidateCompany | None:
        passages = [(number, texts.get(number, "")) for number in mention.passages]
        message = render(filer, label, mention.name, passages, companies)
        return chosen(client.run(RESOLUTION_TASK, message), companies)

    return resolve_records(records, offers, choose, context.settings.llm_concurrency)


def _reads(context: Context, accession: str) -> dict[str, Read]:
    moment = report_lookup(context)[accession]["accepted_at"]
    return {
        "link_records": [accession],
        "annual_report_passages": [accession],
        "annual_report_documents": [accession],
        "annual_reports": report_row(context, accession),
        **candidate_reads(moment),
    }


RESOLVED_LINK_RECORDS = Step(
    name="resolved_link_records",
    version="2",
    compute=_resolved_link_records,
    partitions=_report_accessions,
    inputs=(
        "link_records",
        "annual_report_passages",
        "annual_report_documents",
        "annual_reports",
        "aliases",
        "sic_history",
        "sic_descriptions",
        "universe",
    ),
    reads=_reads,
    parameters=research_model.step_parameters(RESOLUTION_TASK),
    checks=(
        checks.schema(RESOLVED_SCHEMA),
        checks.not_null("accession", "passage", "counterparty_key", "role", "resolution"),
    ),
)

STEPS = (RESOLVED_LINK_RECORDS,)
