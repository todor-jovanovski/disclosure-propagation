"""Brand names for Masking, and each Source's Mask as of a moment (spec 6.1, ADR-0009).

The Research model lists the filer's brand and product-line names from the opening of the business
description in each annual report, with the sentence that names each; a name counts only when its
quote is found in what the model read and the name in its quote. A Source's Mask at a moment uses
its aliases valid and known then and the brands of its reports accepted before it.
"""

from datetime import datetime

import polars as pl

from disprop import checks, research_model
from disprop.extraction import names_in, verified
from disprop.masking import (
    BRAND_TASK,
    BrandNames,
    Mask,
    ReportBlock,
    brand_order,
    build_mask,
    business_opening,
    render,
)
from disprop.passages import common_terms
from disprop.pipeline import Context, Step
from disprop.steps.annual_reports import _report_accessions, filer_names

BRAND_NAMES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # The name's place in the model's list, which orders a report's new brands.
    "position": pl.Int32(),
    "name": pl.String(),
    "quote": pl.String(),
    "quote_verified": pl.Boolean(),
    "name_found": pl.Boolean(),
}


def _brand_names(context: Context, accession: str) -> pl.DataFrame:
    reports = context.tables.read("annual_reports", [context.settings.corpus])
    report = reports.filter(pl.col("accession") == accession).row(0, named=True)
    blocks = context.tables.read("annual_report_blocks", [accession]).sort("block")
    text = business_opening(
        report["form"],
        [
            ReportBlock(row["section"], row["text"], row["table"])
            for row in blocks.iter_rows(named=True)
        ],
    )
    if not text.strip():
        return pl.DataFrame(schema=BRAND_NAMES_SCHEMA)
    documents = context.tables.read("annual_report_documents", [accession])
    filer = filer_names(context, documents, report["cik"])[0]
    label = f"{report['form']} accepted {report['accepted_at'].date().isoformat()}"
    output: BrandNames = research_model.client(context).run(BRAND_TASK, render(filer, label, text))
    rows = [
        {
            "cik": report["cik"],
            "accession": accession,
            "accepted_at": report["accepted_at"],
            "position": position,
            "name": brand.name,
            "quote": brand.quote,
            "quote_verified": verified(brand.quote, text),
            "name_found": names_in(brand.name, brand.quote),
        }
        for position, brand in enumerate(output.brands)
    ]
    return pl.DataFrame(rows, schema=BRAND_NAMES_SCHEMA)


def source_report_accessions(context: Context, cik: int, moment: datetime) -> list[str]:
    """The Source's annual reports in the corpus accepted before a moment."""
    reports = context.tables.read("annual_reports", [context.settings.corpus])
    return (
        reports.filter(pl.col("cik") == cik, pl.col("accepted_at") < moment)
        .get_column("accession")
        .to_list()
    )


def _aliases_by_cik(context: Context) -> dict[int, pl.DataFrame]:
    def build() -> dict[int, pl.DataFrame]:
        aliases = context.tables.read("aliases").select(
            "cik", "key", "kind", "valid_from", "valid_to", "known_at"
        )
        return {
            int(key[0]): frame  # type: ignore[arg-type]
            for key, frame in aliases.partition_by("cik", as_dict=True).items()
        }

    return context.shared("aliases_by_cik", ["aliases"], build)


def source_mask(context: Context, cik: int, moment: datetime) -> Mask:
    """The Mask of a Source's disclosure accepted at a moment."""
    aliases = _aliases_by_cik(context).get(cik)
    names: list[tuple[str, str]] = []
    if aliases is not None:
        valid = aliases.filter(
            pl.col("valid_from").is_null() | (pl.col("valid_from") <= moment),
            pl.col("valid_to").is_null() | (pl.col("valid_to") > moment),
            pl.col("known_at").is_null() | (pl.col("known_at") <= moment),
        )
        names = list(valid.select("key", "kind").unique().iter_rows())
    accessions = [
        accession
        for accession in source_report_accessions(context, cik, moment)
        if accession in set(context.tables.partitions("brand_names"))
    ]
    brands: list[str] = []
    if accessions:
        listed = (
            context.tables.read("brand_names", accessions)
            .filter(pl.col("quote_verified"), pl.col("name_found"))
            .sort("accepted_at", "accession", "position")
        )
        brands = brand_order(listed.get_column("name").to_list())
    excluded = context.shared("masking_exclusions", [], lambda: frozenset(common_terms()))
    return build_mask(names, brands, excluded)


BRAND_NAMES = Step(
    name="brand_names",
    version="1",
    compute=_brand_names,
    partitions=_report_accessions,
    inputs=("annual_reports", "annual_report_blocks", "annual_report_documents", "companies"),
    reads=lambda context, accession: {
        "annual_reports": [context.settings.corpus],
        "annual_report_blocks": [accession],
        "annual_report_documents": [accession],
    },
    parameters=research_model.step_parameters(BRAND_TASK),
    checks=(
        checks.schema(BRAND_NAMES_SCHEMA),
        checks.not_null("accession", "position", "name", "quote"),
    ),
)

STEPS = (BRAND_NAMES,)
