"""Surprise measures of Earnings Event disclosures: SUE, revenue surprise and guidance change.

Each disclosure's partition reads only what was known before its acceptance: its own Reported
figures and guidance, those of the Source's earlier releases in the corpus, the Source's XBRL facts
filed by the day before, and its traded class's splits and stock dividends (spec 6.4).
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

import polars as pl

from disprop import checks
from disprop.figures import Fact
from disprop.pipeline import Context, Read, Step
from disprop.steps.disclosures import disclosure, disclosure_lookup, disclosure_row
from disprop.steps.events import event_disclosure_accessions
from disprop.surprises import (
    MEASURES,
    GuidanceChange,
    Guided,
    ReleaseFigure,
    Split,
    eastern_day,
    guidance_changes,
    surprise,
)
from disprop.tables import Rows

# How far back a disclosure's history reaches: twelve quarters before its own, and the latest
# filing that reported each of them.
HISTORY = timedelta(days=5 * 366)

_KEYS: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
}

SURPRISE_MEASURES_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    # sue or revenue_surprise.
    "measure": pl.String(),
    # computed, no_figure, ambiguous_figure, no_year_ago, short_history or no_dispersion.
    "status": pl.String(),
    "period_end": pl.Date(),
    # The disclosure's figure for its quarter and the same quarter a year earlier, in per-share
    # amounts of the disclosure's shares or in revenue's currency units.
    "value": pl.Float64(),
    "year_ago": pl.Float64(),
    # xbrl, release (the quarter's own release) or derived (its year less nine months).
    "year_ago_source": pl.String(),
    # How many of the eight earlier seasonal changes were known, and their standard deviation.
    "changes": pl.Int32(),
    "dispersion": pl.Float64(),
    "surprise": pl.Float64(),
    # The XBRL concept that revenue's history comes from.
    "concept": pl.String(),
}

GUIDANCE_CHANGES_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "item": pl.String(),
    "label": pl.String(),
    "horizon_period": pl.String(),
    "fiscal_year": pl.String(),
    "status": pl.String(),
    "midpoint": pl.Float64(),
    "currency": pl.String(),
    "percent": pl.Boolean(),
    # matched (a change against prior guidance), initiated (no prior guidance, or it was
    # withdrawn), withdrawn, ambiguous (stated twice differently), unkeyed (no fiscal period or
    # year to match on) or incomparable (prior guidance ambiguous, without a midpoint, zero, or in
    # other units).
    "match": pl.String(),
    "prior_accession": pl.String(),
    "prior_midpoint": pl.Float64(),
    "change": pl.Float64(),
}


def _earnings_accessions(context: Context) -> list[str]:
    return event_disclosure_accessions(context, earnings_only=True)


def _releases(context: Context) -> dict[int, list[tuple[datetime, str]]]:
    """The corpus's Earnings Event disclosures of each Source, in order of acceptance."""

    def build() -> dict[int, list[tuple[datetime, str]]]:
        lookup = disclosure_lookup(context)
        by_cik: dict[int, list[tuple[datetime, str]]] = defaultdict(list)
        for accession in _earnings_accessions(context):
            row = lookup[accession]
            by_cik[row["cik"]].append((row["accepted_at"], accession))
        return {cik: sorted(releases) for cik, releases in by_cik.items()}

    corpus = context.settings.corpus
    return context.shared(f"releases/{corpus}", ["disclosures", "disclosure_classes"], build)


def earlier_releases(context: Context, accession: str) -> list[str]:
    """The Source's Earnings Event disclosures accepted within the history before this one."""
    filing = disclosure_lookup(context)[accession]
    accepted: datetime = filing["accepted_at"]
    return [
        other
        for moment, other in _releases(context).get(filing["cik"], [])
        if accepted - HISTORY <= moment < accepted
    ]


def _facts_known(cik: int, day: date) -> Rows:
    """The Source's XBRL facts filed before the day of a disclosure."""
    return Rows.of(
        where={"cik": cik},
        known="filed",
        at=day - timedelta(days=1),
        columns=["concept", "unit", "period_start", "period_end", "value", "accession"],
    )


def _classes(cik: int, day: date) -> Rows:
    """The Source's traded class on each session of the history."""
    return Rows.of(
        where={"cik": cik}, known="session", since=day - HISTORY, at=day, columns=["security"]
    )


def _actions(securities: list[str], day: date) -> Rows:
    return Rows.of(
        where={"security": securities},
        known="session",
        since=day - HISTORY,
        at=day,
        columns=["split_factor"],
    )


def _securities(classes: pl.DataFrame) -> list[str]:
    return sorted(classes.get_column("security").unique().to_list())


def _surprise_reads(context: Context, accession: str) -> dict[str, Read]:
    filing = disclosure_lookup(context)[accession]
    cik, day = filing["cik"], eastern_day(filing["accepted_at"])
    return {
        "disclosures": disclosure_row(context, accession),
        "reported_figures": [*earlier_releases(context, accession), accession],
        "xbrl_facts": _facts_known(cik, day),
        "universe": _classes(cik, day),
        "daily_returns": _actions(
            _securities(context.tables.select("universe", _classes(cik, day))), day
        ),
    }


def release_figures(frame: pl.DataFrame) -> list[ReleaseFigure]:
    """The verified Reported figures with a value and a period end."""
    verified = frame.filter(
        pl.col("quote_verified"),
        pl.col("value_found"),
        pl.col("value").is_not_null(),
        pl.col("period_end").is_not_null(),
    )
    return [
        ReleaseFigure(
            accession=row["accession"],
            accepted=row["accepted_at"],
            item=row["item"],
            period=row["period"],
            period_end=row["period_end"],
            value=row["value"],
            value_text=row["value_text"],
            scale=row["scale"],
            currency=row["currency"],
        )
        for row in verified.iter_rows(named=True)
    ]


def _splits(context: Context, cik: int, day: date) -> list[Split]:
    """The splits and stock dividends of the Source's traded class over the history."""
    classes = context.tables.select("universe", _classes(cik, day))
    actions = context.tables.select("daily_returns", _actions(_securities(classes), day)).filter(
        pl.col("split_factor") != 1.0
    )
    held = actions.join(classes, on=["session", "security"])
    return [
        Split(session, factor) for session, factor in held.select("session", "split_factor").rows()
    ]


def _keys(filing: dict[str, Any]) -> dict[str, Any]:
    return {key: filing[key] for key in _KEYS}


def _surprise_measures(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    cik, accepted = filing["cik"], filing["accepted_at"]
    day = eastern_day(accepted)
    read = context.tables.partitions("reported_figures")
    figures = release_figures(context.tables.read("reported_figures", read)) if read else []
    own = [figure for figure in figures if figure.accession == accession]
    earlier = [figure for figure in figures if figure.accepted < accepted]
    facts = [
        Fact(
            concept=row["concept"],
            unit=row["unit"],
            period_start=row["period_start"],
            period_end=row["period_end"],
            value=row["value"],
            accession=row["accession"],
            filed=row["filed"],
        )
        for row in context.tables.select("xbrl_facts", _facts_known(cik, day)).iter_rows(named=True)
    ]
    splits = _splits(context, cik, day)
    rows = []
    for item, measure in MEASURES.items():
        result = surprise(item, own, facts, earlier, splits, day)
        rows.append(
            {
                **_keys(filing),
                "measure": measure,
                "status": result.status,
                "period_end": result.period_end,
                "value": result.value,
                "year_ago": result.year_ago,
                "year_ago_source": result.year_ago_source,
                "changes": result.changes,
                "dispersion": result.dispersion,
                "surprise": result.surprise,
                "concept": result.concept,
            }
        )
    return pl.DataFrame(rows, schema=SURPRISE_MEASURES_SCHEMA)


def guided_items(frame: pl.DataFrame) -> list[Guided]:
    """The verified guidance items, with both ends found or withdrawn."""
    verified = frame.filter(pl.col("quote_verified"), pl.col("values_found"))
    return [
        Guided(
            accession=row["accession"],
            accepted=row["accepted_at"],
            item=row["item"],
            label=row["label"],
            horizon_period=row["horizon_period"],
            fiscal_year=row["fiscal_year"],
            status=row["status"],
            low=row["low"],
            high=row["high"],
            currency=row["currency"],
            percent=row["percent"],
        )
        for row in verified.iter_rows(named=True)
    ]


def _change_row(filing: dict[str, Any], result: GuidanceChange) -> dict[str, Any]:
    guided, prior = result.guided, result.prior
    return {
        **_keys(filing),
        "item": guided.item,
        "label": guided.label,
        "horizon_period": guided.horizon_period,
        "fiscal_year": guided.fiscal_year,
        "status": guided.status,
        "midpoint": guided.midpoint,
        "currency": guided.currency,
        "percent": guided.percent,
        "match": result.match,
        "prior_accession": None if prior is None else prior.accession,
        "prior_midpoint": None if prior is None else prior.midpoint,
        "change": result.change,
    }


def _guidance_changes(context: Context, accession: str) -> pl.DataFrame:
    filing = disclosure(context, accession)
    read = context.tables.partitions("guidance")
    items = guided_items(context.tables.read("guidance", read)) if read else []
    own = [guided for guided in items if guided.accession == accession]
    earlier = [guided for guided in items if guided.accepted < filing["accepted_at"]]
    rows = [_change_row(filing, result) for result in guidance_changes(own, earlier)]
    return pl.DataFrame(rows, schema=GUIDANCE_CHANGES_SCHEMA).sort(
        "item", "horizon_period", "fiscal_year", "label"
    )


SURPRISE_MEASURES = Step(
    name="surprise_measures",
    version="1",
    compute=_surprise_measures,
    partitions=_earnings_accessions,
    inputs=("disclosures", "reported_figures", "xbrl_facts", "universe", "daily_returns"),
    reads=_surprise_reads,
    checks=(
        checks.schema(SURPRISE_MEASURES_SCHEMA),
        checks.not_null("accession", "measure", "status"),
        checks.unique("accession", "measure"),
    ),
)

GUIDANCE_CHANGES = Step(
    name="guidance_changes",
    version="1",
    compute=_guidance_changes,
    partitions=_earnings_accessions,
    inputs=("disclosures", "guidance"),
    reads=lambda context, accession: {
        "disclosures": disclosure_row(context, accession),
        "guidance": [*earlier_releases(context, accession), accession],
    },
    checks=(
        checks.schema(GUIDANCE_CHANGES_SCHEMA),
        checks.not_null("accession", "item", "match"),
    ),
)

STEPS = (SURPRISE_MEASURES, GUIDANCE_CHANGES)
