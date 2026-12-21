"""Brand names for Masking, and each Source's Mask as of a moment (spec 6.1, ADR-0009).

The Research model lists the filer's brand and product-line names from the opening of the business
description in each annual report, with the sentence that names each; a name counts only when its
quote is found in what the model read and the name in its quote. A Source's Mask at a moment uses
its names, short forms, acronyms and tickers known then, current or given up, since a former name
("formerly AmerisourceBergen") names the Source as surely and an end is often learnt only after it
came; its subsidiaries listed then, since a unit it sold can be a counterparty; and the brands of
its reports accepted before it. Masking decides first words by the text itself (`build_mask`).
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
from disprop.pipeline import Context, Read, Step
from disprop.steps.aliases import aliases_as_of
from disprop.steps.annual_reports import (
    _report_accessions,
    annual_report,
    filer_name,
    report_row,
    reports_before,
    source_reports,
)
from disprop.tables import Rows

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
    report = annual_report(context, accession)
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
    filer = filer_name(context, documents, report["cik"])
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


# A Mask reads its aliases' keys and kinds and their ends, not how SEC capitalized a name.
_MASK_COLUMNS = ("key", "kind")
_MASK_KINDS = ("name", "short_name", "acronym", "ticker", "subsidiary")


def _mask_aliases(moment: datetime, cik: int) -> Rows:
    return aliases_as_of(moment, cik=cik, kinds=_MASK_KINDS, columns=_MASK_COLUMNS)


def mask_reads(context: Context, cik: int, moment: datetime) -> dict[str, Read]:
    """What a Source's Mask at a moment reads: its aliases and annual reports as known then."""
    return {
        "aliases": _mask_aliases(moment, cik),
        "annual_reports": source_reports(context, cik, moment),
        "brand_names": reports_before(context, cik, moment),
    }


def source_mask(context: Context, cik: int, moment: datetime) -> Mask:
    """The Mask of a Source's disclosure accepted at a moment."""
    aliases = context.tables.select("aliases", _mask_aliases(moment, cik))
    masked = aliases.filter(
        (pl.col("kind") != "subsidiary")
        | pl.col("valid_to").is_null()
        | (pl.col("valid_to") > moment)
    )
    names = list(masked.select("key", "kind").unique(maintain_order=True).iter_rows())
    reports = context.tables.select("annual_reports", source_reports(context, cik, moment))
    earlier = reports.filter(pl.col("accepted_at") < moment).sort("accepted_at", "accession")
    accessions = [
        accession
        for accession in earlier.get_column("accession").to_list()
        if context.tables.exists("brand_names", accession)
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
    version="2",
    compute=_brand_names,
    partitions=_report_accessions,
    inputs=("annual_reports", "annual_report_blocks", "annual_report_documents"),
    reads=lambda context, accession: {
        "annual_reports": report_row(context, accession),
        "annual_report_blocks": [accession],
        "annual_report_documents": [accession],
    },
    parameters=research_model.step_parameters(BRAND_TASK),
    concurrent=True,
    checks=(
        checks.schema(BRAND_NAMES_SCHEMA),
        checks.not_null("accession", "position", "name", "quote"),
    ),
)

STEPS = (BRAND_NAMES,)
