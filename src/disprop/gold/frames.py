"""The Gold set's sampling frames, read from the store (spec 9.1, ADR-0012).

A frame holds the units the full corpus would process, outside the development sample's firms, as
filed while their filer was in the Universe: at the last session on or before the acceptance date,
or for filings accepted before the price history starts (2015), at its first session. Each unit
carries the strata it is drawn by: era, filer type, Fama-French 12 sector from the SIC code then,
and size tercile among the Universe's companies then (0 when the market value is unknown), as the
Calibration groups count it.
"""

from datetime import date

import polars as pl

from disprop import development_sample
from disprop.baseline_ranges import size_groups
from disprop.gold.sampling import SEED, era_expr, split_expr
from disprop.sectors import sector_expr
from disprop.steps.annual_reports import corpus_reports
from disprop.steps.disclosures import SIX_K_FORMS, corpus_disclosures
from disprop.tables import Tables

EASTERN = "America/New_York"
DOMESTIC_FORMS = ("10-K", "10-KT", "8-K")
# Events run from 2017 (spec 3.2), so Shock cards are drawn from then.
FIRST_EVENT_DATE = date(2017, 1, 1)

# Shock card units by kind: Earnings Events filed on 8-K, 6-Ks that may release results or
# guidance, and 8-K Material Events, of which those whose only Event item is 5.02 may report a
# CEO or CFO change.
EARNINGS_8K = "earnings_8k"
SIX_K = "six_k"
MATERIAL = "material"


def _outside_development_sample(frame: pl.DataFrame) -> pl.DataFrame:
    return frame.filter(~pl.col("cik").is_in(list(development_sample.FIRMS)))


def annual_report_units(filings: pl.DataFrame, filers: pl.DataFrame) -> pl.DataFrame:
    """`filers` holds each filing of a Listed firm with the filer it counts for."""
    return _outside_development_sample(corpus_reports(filings, "full", filers))


def disclosure_units(
    event_filings: pl.DataFrame, filings: pl.DataFrame, filers: pl.DataFrame
) -> pl.DataFrame:
    return _outside_development_sample(corpus_disclosures(event_filings, filings, "full", filers))


def six_k_units(disclosures: pl.DataFrame) -> pl.DataFrame:
    return disclosures.filter(pl.col("form").is_in(SIX_K_FORMS))


def officer_change_units(disclosures: pl.DataFrame) -> pl.DataFrame:
    """8-Ks whose only Event item is 5.02: candidates for a CEO or CFO change."""
    return disclosures.filter(pl.col("form") == "8-K", pl.col("needs_classification"))


def shock_card_units(disclosures: pl.DataFrame) -> pl.DataFrame:
    """Disclosures from 2017 that are Events or may be one, each with its kind."""
    return disclosures.filter(
        pl.col("accepted_at").dt.convert_time_zone(EASTERN).dt.date() >= FIRST_EVENT_DATE
    ).with_columns(
        pl.when(pl.col("form").is_in(SIX_K_FORMS))
        .then(pl.lit(SIX_K))
        .when(pl.col("event_class") == "earnings")
        .then(pl.lit(EARNINGS_8K))
        .otherwise(pl.lit(MATERIAL))
        .alias("kind")
    )


def universe_sizes(tables: Tables) -> pl.DataFrame:
    """Each Universe company's size tercile and SIC code per session."""
    universe = (
        pl.scan_parquet(tables.glob("universe"))
        .filter(pl.col("in_universe"))
        .select("session", "cik", "market_cap", "sic", "in_universe")
        .collect()
    )
    return size_groups(universe).select(
        "session", "cik", pl.col("size_group").alias("size_tercile"), "sic"
    )


def with_strata(
    units: pl.DataFrame, sizes: pl.DataFrame, sessions: pl.DataFrame, seed: int = SEED
) -> pl.DataFrame:
    """Units filed while their filer was in the Universe, with their strata and split.

    `sizes` holds the Universe's rows per session with `size_tercile` and `sic`, and `sessions`
    the trading sessions. Adds `key` (the accession), `accepted_date` (Eastern), `session`,
    `era`, `filer_type`, `sic`, `sector`, `size_tercile` and `split`.
    """
    first = sizes.get_column("session").min()
    calendar = sessions.select(pl.col("session").alias("accepted_date"), pl.col("session")).sort(
        "accepted_date"
    )
    dated = (
        units.with_columns(
            pl.col("accepted_at").dt.convert_time_zone(EASTERN).dt.date().alias("accepted_date")
        )
        .sort("accepted_date")
        .join_asof(calendar, on="accepted_date", strategy="backward")
        .with_columns(
            pl.when(pl.col("session").is_null() | (pl.col("session") < first))
            .then(pl.lit(first))
            .otherwise(pl.col("session"))
            .alias("session")
        )
    )
    return (
        dated.join(sizes, on=["cik", "session"], how="inner")
        .with_columns(
            pl.col("accession").alias("key"),
            era_expr("accepted_date").alias("era"),
            pl.when(pl.col("form").is_in(DOMESTIC_FORMS))
            .then(pl.lit("domestic"))
            .otherwise(pl.lit("foreign"))
            .alias("filer_type"),
            sector_expr("sic").alias("sector"),
            split_expr(seed).alias("split"),
        )
        .sort("accepted_at", "accession")
    )
