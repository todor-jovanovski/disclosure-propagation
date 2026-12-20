"""What the labeling tool shows of an item: the text to label, in panels, and its context.

An annual-report passage is shown under its report's name with the passages around it; a filing
is shown document by document, as the classification and Shock statement tasks read it, and a
Shock card disclosure also lists its Source's earlier disclosures, for Novelty, whose documents are
fetched when opened. Every panel's text is what quotes are checked against.
"""

from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

import polars as pl

from disprop.documents import Block, decode, document_blocks
from disprop.gold.keys import with_passage_keys
from disprop.novelty import MAX_SPAN_DAYS
from disprop.pipeline import Context
from disprop.sources import edgar
from disprop.steps.disclosures import EARNINGS_ITEM, INDEX_TYPE, SIX_K_FORMS, filing_documents
from disprop.steps.events import MATERIAL_ITEMS

# Passages shown on each side of the one being labeled.
NEIGHBOURS = 2


@dataclass(frozen=True)
class Panel:
    title: str
    blocks: list[Block]
    # The text being labeled, as opposed to context around it.
    focus: bool = True

    def text(self) -> str:
        return "\n".join(block.text for block in self.blocks)

    def as_json(self) -> dict[str, Any]:
        return {
            "title": self.title,
            "focus": self.focus,
            "blocks": [{"text": block.text, "table": block.table} for block in self.blocks],
        }


@dataclass(frozen=True)
class Content:
    heading: str
    panels: list[Panel]
    details: dict[str, Any] = field(default_factory=dict)

    def text(self) -> str:
        """The text being labeled, which quotes must come from."""
        return "\n".join(panel.text() for panel in self.panels if panel.focus)

    def as_json(self) -> dict[str, Any]:
        return {
            "heading": self.heading,
            "panels": [panel.as_json() for panel in self.panels],
            "details": self.details,
        }


def _filer(context: Context, documents: pl.DataFrame, cik: int) -> str:
    names = [
        name
        for row in documents.filter(pl.col("type") == INDEX_TYPE).iter_rows(named=True)
        for name, filer in edgar.parse_filing_filers(decode(context.raw.read_bytes(row["sha256"])))
        if filer == cik
    ]
    return names[0] if names else str(cik)


def passage_content(context: Context, accession: str, passage_key: str) -> Content:
    """A passage of a report with its neighbours, found by its key."""
    passages = with_passage_keys(context.tables.read("annual_report_passages", [accession]))
    ordered = passages.sort("passage")
    keys = ordered.get_column("passage_key").to_list()
    if passage_key not in keys:
        raise KeyError(f"{accession} has no passage {passage_key}; its passages were rebuilt")
    position = keys.index(passage_key)
    documents = context.tables.read("annual_report_documents", [accession])
    first = ordered.row(position, named=True)
    filer = _filer(context, documents, first["cik"])
    panels = []
    for index in range(max(0, position - NEIGHBOURS), min(len(keys), position + NEIGHBOURS + 1)):
        row = ordered.row(index, named=True)
        title = f"Item {row['section']}" + (f", {row['heading']}" if row["heading"] else "")
        blocks = [Block(line, table=row["table"]) for line in row["text"].split("\n")]
        panels.append(Panel(title, blocks, focus=index == position))
    return Content(
        heading=f"{filer}: {first['form']} accepted {first['accepted_at'].date().isoformat()}",
        panels=panels,
        details={"accession": accession, "passage": first["passage"], "filer": filer},
    )


def filing_content(context: Context, filing: dict[str, Any]) -> Content:
    """A disclosure's documents, from the store or fetched now; `filing` is its filings row."""
    accession = filing["accession"]
    if context.tables.exists("disclosure_documents", accession):
        documents = context.tables.read("disclosure_documents", [accession])
    else:
        documents = filing_documents(context, filing)
    filer = _filer(context, documents, filing["cik"])
    panels = [
        Panel(
            row["description"] or row["type"] or row["document"],
            document_blocks(context.raw.read_bytes(row["sha256"]), row["document"]),
        )
        for row in documents.filter(pl.col("type") != INDEX_TYPE)
        .sort("sequence")
        .iter_rows(named=True)
    ]
    items = filing.get("items") or []
    form = filing["form"] + (f" (items {', '.join(items)})" if items else "")
    return Content(
        heading=f"{filer}: {form} accepted {filing['accepted_at']:%Y-%m-%d %H:%M} UTC",
        panels=panels,
        details={"accession": accession, "filer": filer, "form": filing["form"], "items": items},
    )


def filing_row(context: Context, accession: str) -> dict[str, Any]:
    filings = context.tables.read("filings").filter(pl.col("accession") == accession)
    if filings.is_empty():
        raise KeyError(f"no filing {accession}")
    return filings.row(0, named=True)


def earlier_disclosures(context: Context, filing: dict[str, Any]) -> list[dict[str, Any]]:
    """The Source's 8-Ks with an Event item and its 6-Ks in the 400 days before a disclosure,
    latest first: where its Novelty is judged from."""
    since = filing["accepted_at"] - timedelta(days=MAX_SPAN_DAYS)
    filings = context.tables.read("filings").filter(
        pl.col("cik") == filing["cik"],
        pl.col("accepted_at") < filing["accepted_at"],
        pl.col("accepted_at") >= since,
    )
    event_items = [EARNINGS_ITEM, *MATERIAL_ITEMS]
    has_event_item = pl.col("items").list.set_intersection(event_items).list.len() > 0
    earlier = filings.filter(
        pl.col("form").is_in(SIX_K_FORMS) | ((pl.col("form") == "8-K") & has_event_item)
    )
    return [
        {
            "accession": row["accession"],
            "form": row["form"],
            "accepted_at": row["accepted_at"].isoformat(),
            "items": row["items"] or [],
            "description": row["primary_doc_description"],
        }
        for row in earlier.sort("accepted_at", descending=True).iter_rows(named=True)
    ]
