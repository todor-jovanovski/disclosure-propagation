"""Release kinds, Reported figures and guidance of Earnings Event disclosures (spec 6.2, 6.4).

One Research model call per disclosure reads its masked excerpt, and three datasets keep its parts:
the Release kind, the figures and the guidance; the cache answers the second and third reads. Every
8-K with Item 2.02 is read, and a 6-K once it is classified as an Earnings Event. `figure_checks`
compares the EPS and revenue read with the XBRL facts filed later for the same period.
"""

from datetime import datetime
from typing import Any

import polars as pl

from disprop import checks, research_model
from disprop.extraction import verified
from disprop.figures import (
    CHECK_CONCEPTS,
    FIGURES_TASK,
    Fact,
    FigureToCheck,
    ReportedFigures,
    check_figure,
    excerpt,
    iso_date,
    render,
    scaled,
    value_in_quote,
)
from disprop.pipeline import Context, Step
from disprop.steps.disclosures import SIX_K_FORMS, disclosure_blocks
from disprop.steps.masking import source_mask, source_report_accessions

_KEYS: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
}

RELEASE_KINDS_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    # scheduled_release, preliminary_release or update, as the model read it.
    "release_kind": pl.String(),
    "kind_quote": pl.String(),
    # Only a kind whose quote is found counts; otherwise the kind is unknown.
    "kind_verified": pl.Boolean(),
}

REPORTED_FIGURES_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "item": pl.String(),
    "period": pl.String(),
    "period_end": pl.Date(),
    "value_text": pl.String(),
    # The value times its scale, in its currency; null when the text is not a number.
    "value": pl.Float64(),
    "scale": pl.String(),
    "currency": pl.String(),
    "quote": pl.String(),
    "quote_verified": pl.Boolean(),
    "value_found": pl.Boolean(),
}

GUIDANCE_SCHEMA: dict[str, pl.DataType] = {
    **_KEYS,
    "item": pl.String(),
    "label": pl.String(),
    "horizon": pl.String(),
    "horizon_end": pl.Date(),
    "status": pl.String(),
    "low_text": pl.String(),
    "high_text": pl.String(),
    "low": pl.Float64(),
    "high": pl.Float64(),
    "scale": pl.String(),
    "currency": pl.String(),
    "percent": pl.Boolean(),
    "quote": pl.String(),
    "quote_verified": pl.Boolean(),
    # Both ends appear in the quote as written; a withdrawal has none to find.
    "values_found": pl.Boolean(),
}

FIGURE_CHECKS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "item": pl.String(),
    "period": pl.String(),
    "period_end": pl.Date(),
    "value": pl.Float64(),
    "currency": pl.String(),
    "xbrl_value": pl.Float64(),
    "xbrl_concept": pl.String(),
    "xbrl_accession": pl.String(),
    "status": pl.String(),
}


def _earnings_accessions(context: Context) -> list[str]:
    """The corpus's Earnings Event disclosures: 8-Ks with Item 2.02 and classified 6-Ks."""
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    eight_ks = disclosures.filter(pl.col("form") == "8-K", pl.col("event_class") == "earnings")
    six_ks = set(disclosures.filter(pl.col("form").is_in(SIX_K_FORMS)).get_column("accession"))
    classified = [
        accession for accession in context.tables.partitions("disclosure_classes")
        if accession in six_ks
    ]  # fmt: skip
    confirmed = (
        context.tables.read("disclosure_classes", classified)
        .filter(pl.col("is_event"))
        .get_column("accession")
        .to_list()
        if classified
        else []
    )
    return sorted(eight_ks.get_column("accession").to_list() + confirmed)


def _filing(context: Context, accession: str) -> dict[str, Any]:
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    return disclosures.filter(pl.col("accession") == accession).row(0, named=True)


def figures_call(context: Context, accession: str) -> tuple[dict[str, Any], str, ReportedFigures]:
    """The disclosure, the masked excerpt the model read, and its answer."""
    filing = _filing(context, accession)
    mask = source_mask(context, filing["cik"], filing["accepted_at"])
    text = mask(excerpt(disclosure_blocks(context, accession)))
    message = render(filing["form"], filing["accepted_at"].date().isoformat(), text)
    return filing, text, research_model.client(context).run(FIGURES_TASK, message)


def _keys(filing: dict[str, Any]) -> dict[str, Any]:
    return {key: filing[key] for key in _KEYS}


def _release_kinds(context: Context, accession: str) -> pl.DataFrame:
    filing, text, output = figures_call(context, accession)
    row = {
        **_keys(filing),
        "release_kind": output.release_kind,
        "kind_quote": output.kind_quote,
        "kind_verified": verified(output.kind_quote, text),
    }
    return pl.DataFrame([row], schema=RELEASE_KINDS_SCHEMA)


def _reported_figures(context: Context, accession: str) -> pl.DataFrame:
    filing, text, output = figures_call(context, accession)
    rows = [
        {
            **_keys(filing),
            "item": figure.item,
            "period": figure.period,
            "period_end": iso_date(figure.period_end),
            "value_text": figure.value,
            "value": scaled(figure.value, figure.scale),
            "scale": figure.scale,
            "currency": figure.currency.upper(),
            "quote": figure.quote,
            "quote_verified": verified(figure.quote, text),
            "value_found": value_in_quote(figure.value, figure.quote),
        }
        for figure in output.figures
    ]
    return pl.DataFrame(rows, schema=REPORTED_FIGURES_SCHEMA)


def _guidance(context: Context, accession: str) -> pl.DataFrame:
    filing, text, output = figures_call(context, accession)
    rows = [
        {
            **_keys(filing),
            "item": item.item,
            "label": item.label,
            "horizon": item.horizon,
            "horizon_end": iso_date(item.horizon_end),
            "status": item.status,
            "low_text": item.low,
            "high_text": item.high,
            "low": scaled(item.low, item.scale),
            "high": scaled(item.high, item.scale),
            "scale": item.scale,
            "currency": item.currency.upper(),
            "percent": item.percent,
            "quote": item.quote,
            "quote_verified": verified(item.quote, text),
            "values_found": item.status == "withdrawn"
            or (value_in_quote(item.low, item.quote) and value_in_quote(item.high, item.quote)),
        }
        for item in output.guidance
    ]
    return pl.DataFrame(rows, schema=GUIDANCE_SCHEMA)


def _figure_checks(context: Context, corpus: str) -> pl.DataFrame:
    accessions = set(_earnings_accessions(context))
    read = [
        partition
        for partition in context.tables.partitions("reported_figures")
        if partition in accessions
    ]
    if not read:
        return pl.DataFrame(schema=FIGURE_CHECKS_SCHEMA)
    figures = context.tables.read("reported_figures", read).filter(
        pl.col("quote_verified"), pl.col("value_found"), pl.col("item").is_in(list(CHECK_CONCEPTS))
    )
    concepts = sorted(set().union(*CHECK_CONCEPTS.values()))
    facts = (
        pl.scan_parquet(context.tables.glob("xbrl_facts"))
        .filter(
            pl.col("cik").is_in(figures.get_column("cik").unique().to_list()),
            pl.col("concept").is_in(concepts),
        )
        .collect()
    )
    by_cik: dict[int, list[Fact]] = {}
    for fact in facts.iter_rows(named=True):
        by_cik.setdefault(fact["cik"], []).append(
            Fact(
                concept=fact["concept"],
                unit=fact["unit"],
                period_start=fact["period_start"],
                period_end=fact["period_end"],
                value=fact["value"],
                accession=fact["accession"],
                filed=fact["filed"],
            )
        )
    rows = []
    for figure in figures.iter_rows(named=True):
        accepted: datetime = figure["accepted_at"]
        check = check_figure(
            FigureToCheck(
                item=figure["item"],
                period=figure["period"],
                period_end=figure["period_end"],
                value=figure["value"],
                value_text=figure["value_text"],
                scale=figure["scale"],
                currency=figure["currency"],
                accepted=accepted.date(),
            ),
            by_cik.get(figure["cik"], []),
        )
        rows.append(
            {
                **{key: figure[key] for key in ("cik", "accession", "item", "period")},
                "period_end": figure["period_end"],
                "value": figure["value"],
                "currency": figure["currency"],
                "xbrl_value": check.xbrl_value,
                "xbrl_concept": check.xbrl_concept,
                "xbrl_accession": check.xbrl_accession,
                "status": check.status,
            }
        )
    return pl.DataFrame(rows, schema=FIGURE_CHECKS_SCHEMA).sort("accession", "item", "period")


def _reads(context: Context, accession: str) -> dict[str, list[str]]:
    filing = _filing(context, accession)
    reads = {
        "disclosures": [context.settings.corpus],
        "disclosure_documents": [accession],
        "annual_reports": [context.settings.corpus],
        "brand_names": [
            report
            for report in source_report_accessions(context, filing["cik"], filing["accepted_at"])
            if report in set(context.tables.partitions("brand_names"))
        ],
    }
    if filing["form"] in SIX_K_FORMS:
        reads["disclosure_classes"] = [accession]
    else:
        reads["disclosure_classes"] = []
    return reads


def _figures_step(name: str, compute: Any, schema: dict[str, pl.DataType], *required: str) -> Step:
    return Step(
        name=name,
        version="1",
        compute=compute,
        partitions=_earnings_accessions,
        inputs=(
            "disclosures",
            "disclosure_classes",
            "disclosure_documents",
            "aliases",
            "annual_reports",
            "brand_names",
        ),
        reads=_reads,
        parameters=research_model.step_parameters(FIGURES_TASK),
        checks=(checks.schema(schema), checks.not_null("accession", *required)),
    )


RELEASE_KINDS = _figures_step(
    "release_kinds", _release_kinds, RELEASE_KINDS_SCHEMA, "release_kind", "kind_verified"
)
REPORTED_FIGURES = _figures_step(
    "reported_figures", _reported_figures, REPORTED_FIGURES_SCHEMA, "item", "period", "quote"
)
GUIDANCE = _figures_step("guidance", _guidance, GUIDANCE_SCHEMA, "item", "status", "quote")

FIGURE_CHECKS = Step(
    name="figure_checks",
    version="1",
    compute=_figure_checks,
    partitions=lambda context: [context.settings.corpus],
    inputs=("reported_figures", "xbrl_facts", "disclosures", "disclosure_classes"),
    reads=lambda _, corpus: {"disclosures": [corpus]},
    checks=(
        checks.schema(FIGURE_CHECKS_SCHEMA),
        checks.not_null("accession", "item", "status"),
    ),
)

STEPS = (RELEASE_KINDS, REPORTED_FIGURES, GUIDANCE, FIGURE_CHECKS)
