"""Aliases: the dated names under which a company can be named in a filing (spec 5.4).

A company's own names follow one another: its first name from its first EDGAR filing, each later
one from the rename into it, each until the rename out of it. A name is known from its start, and
never before the company's first filing, so a company is no candidate for filings made before it
filed anything. All of a company's names are of one kind and a rename only adds an end and the next
name, so what an earlier filing saw stays the same; whether a name was still the company's at a
moment is read from its end. Short forms ("Micron" for Micron Technology) share their name's dates,
and acronyms ("AMD") and first words ("Delta" for Delta Air Lines, "Ford" for Ford Motor) hold
only while the company is listed, from its first ticker sighting. Only a company with an industry
code gets first words, which leaves out funds, to which SEC gives none, since a fund family's
dozens of listed funds ("BlackRock MuniYield Fund") would crowd the candidates for its manager.
First words serve entity resolution alone: the passage filter would take every "General" and
"United" for a company, and Masking decides a first word by the text it masks. Subsidiaries are
known from the first annual report listing them, until a later report of the same parent with a
subsidiary list omits them. Tickers are known from their first sighting and end at the first
observation that lacks them (the listings step), when the end became known, rather than at their
last sighting; one that SEC's current company data still lists stays valid, so the Source's ticker
is masked in filings accepted after the latest snapshot too. A company is listed until its last
ticker ends.
"""

from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime, time
from typing import Any

import polars as pl

from disprop import checks
from disprop.entities import acronyms, first_word, normalize_name, short_form
from disprop.pipeline import Context, Step
from disprop.tables import Rows

ALIASES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "name": pl.String(),
    "key": pl.String(),
    # "name" (one of the company's own names, current or given up), "short_name", "acronym",
    # "first_word", "subsidiary" or "ticker".
    "kind": pl.String(),
    "valid_from": pl.Datetime("us", "UTC"),
    "valid_to": pl.Datetime("us", "UTC"),
    "known_at": pl.Datetime("us", "UTC"),
}


def aliases_as_of(
    moment: datetime,
    *,
    cik: int | None = None,
    kinds: Sequence[str] | None = None,
    columns: Sequence[str] | None = None,
) -> Rows:
    """Aliases as known at a moment, of one company or all, of some kinds or all.

    An end after the moment reads as open: a name given up later was still the company's then.
    """
    where: dict[str, object] = {}
    if cik is not None:
        where["cik"] = cik
    if kinds is not None:
        where["kind"] = tuple(kinds)
    return Rows.of(where=where, known="known_at", at=moment, ends=["valid_to"], columns=columns)


def _moment(day: date | None) -> datetime | None:
    return None if day is None else datetime.combine(day, time(), tzinfo=UTC)


def own_names(company: Mapping[str, Any]) -> list[tuple[str, date | None, date | None]]:
    """A company's names in order, each from its first filing or the rename into it to the next.

    The start of a name is the end of the one before, rather than the start SEC records with a
    former name, so that a name's dates never change once it is known.
    """
    former = sorted(
        (name for name in company["former_names"] if name["valid_to"] is not None),
        key=lambda name: name["valid_to"],
    )
    starts = [company["first_filed"], *(name["valid_to"] for name in former)]
    names = [*((name["name"], name["valid_to"]) for name in former), (company["name"], None)]
    return [(name, start, end) for (name, end), start in zip(names, starts, strict=True)]


def listing_spans(listings: pl.DataFrame) -> dict[int, tuple[datetime, datetime | None]]:
    """Each company's listing: from its first ticker sighting until its last ticker ends, open
    while SEC has one."""
    spans = listings.group_by("cik").agg(
        pl.col("first_seen").min().alias("start"),
        pl.when(pl.col("from_current").any())
        .then(None)
        .otherwise(pl.col("ended_at").max())
        .alias("end"),
    )
    return {cik: (start, end) for cik, start, end in spans.iter_rows()}


def _latest(*moments: datetime | None) -> datetime | None:
    """The latest of some starts, where None is no start at all."""
    known = [moment for moment in moments if moment is not None]
    return max(known) if known else None


def _earliest(*moments: datetime | None) -> datetime | None:
    """The earliest of some ends, where None is no end at all."""
    known = [moment for moment in moments if moment is not None]
    return min(known) if known else None


def name_aliases(
    companies: pl.DataFrame, listed: Mapping[int, tuple[datetime, datetime | None]]
) -> list[dict[str, Any]]:
    """Each company's names with their Valid and Knowledge times, their short forms and acronyms."""
    rows: list[dict[str, Any]] = []
    for company in companies.iter_rows(named=True):
        first = _moment(company["first_filed"])
        span = listed.get(company["cik"])
        for name, start_day, end_day in own_names(company):
            key = normalize_name(name)
            if not key:
                continue
            start, end = _moment(start_day), _moment(end_day)
            known = _latest(start, first)
            variants = [(key, "name", start, end, known)]
            if (short := short_form(key)) != key:
                variants.append((short, "short_name", start, end, known))
            if span is not None and len(key.split()) >= 2:
                listed_from = _latest(start, span[0])
                listed_to = _earliest(end, span[1])
                if listed_from is None or listed_to is None or listed_from < listed_to:
                    listed_known = _latest(known, span[0])
                    variants.extend(
                        (acronym.lower(), "acronym", listed_from, listed_to, listed_known)
                        for acronym in acronyms(name)
                    )
                    word = first_word(key)
                    if word is not None and company["sic"] is not None:
                        variants.append((word, "first_word", listed_from, listed_to, listed_known))
            rows.extend(
                {
                    "cik": company["cik"],
                    "name": name,
                    "key": alias_key,
                    "kind": kind,
                    "valid_from": valid_from,
                    "valid_to": valid_to,
                    "known_at": known_at,
                }
                for alias_key, kind, valid_from, valid_to, known_at in variants
            )
    return rows


def subsidiary_aliases(subsidiaries: pl.DataFrame) -> pl.DataFrame:
    """Subsidiary names valid from the report listing them to the first later one omitting them."""
    reports = (
        subsidiaries.select("cik", "accession", "accepted_at")
        .unique()
        .sort("cik", "accepted_at")
        .with_columns(pl.int_range(pl.len()).over("cik").alias("report"))
    )
    listed = subsidiaries.join(reports.select("accession", "report"), on="accession")
    # Runs of consecutive reports listing a name: the report number minus its rank is constant.
    runs = (
        listed.sort("cik", "key", "report")
        .with_columns((pl.col("report") - pl.int_range(pl.len()).over("cik", "key")).alias("run"))
        .group_by("cik", "key", "run")
        .agg(
            pl.col("name").first(),
            pl.col("accepted_at").min().alias("valid_from"),
            pl.col("report").max().alias("last_report"),
        )
    )
    omitted = reports.select(
        "cik",
        (pl.col("report") - 1).alias("last_report"),
        pl.col("accepted_at").alias("valid_to"),
    )
    return runs.join(omitted, on=["cik", "last_report"], how="left").select(
        "cik",
        "name",
        "key",
        pl.lit("subsidiary").alias("kind"),
        "valid_from",
        "valid_to",
        pl.col("valid_from").alias("known_at"),
    )


def ticker_aliases(listings: pl.DataFrame) -> pl.DataFrame:
    return listings.select(
        "cik",
        pl.col("symbol").alias("name"),
        pl.col("symbol").str.to_lowercase().alias("key"),
        pl.lit("ticker").alias("kind"),
        pl.col("first_seen").alias("valid_from"),
        pl.col("ended_at").alias("valid_to"),
        pl.col("first_seen").alias("known_at"),
    )


def _aliases(context: Context, _: str) -> pl.DataFrame:
    listings = context.tables.read("listings")
    names = pl.DataFrame(
        name_aliases(context.tables.read("companies"), listing_spans(listings)),
        schema=ALIASES_SCHEMA,
    )
    parts = [names, ticker_aliases(listings)]
    if context.tables.partitions("annual_report_subsidiaries"):
        parts.append(subsidiary_aliases(context.tables.read("annual_report_subsidiaries")))
    return (
        pl.concat([part.cast(pl.Schema(ALIASES_SCHEMA)) for part in parts])
        .filter(pl.col("key").str.len_chars() >= 2)
        .unique(maintain_order=True)
        .sort("cik", "kind", "key", "valid_from", nulls_last=True)
    )


ALIASES = Step(
    name="aliases",
    version="4",
    compute=_aliases,
    partitions=lambda _: ["all"],
    inputs=("companies", "listings", "annual_report_subsidiaries"),
    checks=(
        checks.schema(ALIASES_SCHEMA),
        checks.not_null("cik", "name", "key", "kind"),
    ),
)

STEPS = (ALIASES,)
