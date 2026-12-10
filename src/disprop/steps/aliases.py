"""Aliases: the dated names under which a company can be named in a filing (spec 5.4).

A company's SEC name is valid from its last rename and its former names over their recorded
periods; short forms ("Micron" for Micron Technology) and acronyms ("AMD") share their validity.
Subsidiaries are known from the first annual report listing them, until a later report of the same
parent with a subsidiary list omits them. Tickers are known from their first sighting, and one that
SEC's current company data still lists stays valid, so the Source's ticker is masked in filings
accepted after the latest snapshot too.
"""

from datetime import UTC, date, datetime, time
from typing import Any

import polars as pl

from disprop import checks
from disprop.entities import acronyms, normalize_name, short_form
from disprop.pipeline import Context, Step

ALIASES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "name": pl.String(),
    "key": pl.String(),
    # "name", "former_name", "short_name", "acronym", "subsidiary" or "ticker".
    "kind": pl.String(),
    "valid_from": pl.Datetime("us", "UTC"),
    "valid_to": pl.Datetime("us", "UTC"),
    "known_at": pl.Datetime("us", "UTC"),
}


def _moment(day: date | None) -> datetime | None:
    return None if day is None else datetime.combine(day, time(), tzinfo=UTC)


def name_aliases(companies: pl.DataFrame) -> list[dict[str, Any]]:
    """Each company's names with their validity, plus their short forms and acronyms."""
    rows: list[dict[str, Any]] = []
    for company in companies.iter_rows(named=True):
        former = company["former_names"]
        renamed = max((name["valid_to"] for name in former if name["valid_to"]), default=None)
        names = [(company["name"], "name", None, renamed)]
        names.extend(
            (name["name"], "former_name", name["valid_from"], name["valid_to"]) for name in former
        )
        for name, kind, valid_from, valid_to in names:
            key = normalize_name(name)
            if not key:
                continue
            start = _moment(renamed if kind == "name" else valid_from)
            end = None if kind == "name" else _moment(valid_to)
            variants = [(name, key, kind)]
            if (short := short_form(key)) != key:
                variants.append((name, short, "short_name"))
            if company["exchanges"] and len(key.split()) >= 2:
                variants.extend((name, acronym.lower(), "acronym") for acronym in acronyms(name))
            rows.extend(
                {
                    "cik": company["cik"],
                    "name": alias_name,
                    "key": alias_key,
                    "kind": alias_kind,
                    "valid_from": start,
                    "valid_to": end,
                    "known_at": start,
                }
                for alias_name, alias_key, alias_kind in variants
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
        pl.when(pl.col("from_current")).then(None).otherwise(pl.col("last_seen")).alias("valid_to"),
        pl.col("first_seen").alias("known_at"),
    )


def _aliases(context: Context, _: str) -> pl.DataFrame:
    names = pl.DataFrame(name_aliases(context.tables.read("companies")), schema=ALIASES_SCHEMA)
    parts = [names, ticker_aliases(context.tables.read("listings"))]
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
    version="2",
    compute=_aliases,
    partitions=lambda _: ["all"],
    inputs=("companies", "listings", "annual_report_subsidiaries"),
    checks=(
        checks.schema(ALIASES_SCHEMA),
        checks.not_null("cik", "name", "key", "kind"),
    ),
)

STEPS = (ALIASES,)
