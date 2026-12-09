"""Annual reports of the corpus: documents, the text blocks of kept sections, and passages.

Each annual report is its own partition, so the development sample's work is reused by the full
corpus and the live pipeline adds one partition per new report. Documents are fetched once into the
raw store: the report itself, exhibits that carry report content (a 10-K's annual report to
security holders, a 20-F's additional exhibits, every exhibit of a 40-F, whose Annual Information
Form, MD&A and financial statements are exhibits) and the subsidiary list (10-K Exhibit 21, 20-F
Exhibit 8), which feeds entity resolution. The filing's index page is kept as a document too,
because it names the filers as they were called when they filed. Passages keep the signals of the
lexical filter with the selection, so the filter's recall can be measured on every passage.
"""

import hashlib
import logging
import re
from typing import Any

import polars as pl

from disprop import checks, development_sample
from disprop.documents import Block, decode, document_blocks
from disprop.entities import acronyms, normalize_name, short_form, subsidiary_names
from disprop.passages import (
    BlockRow,
    KnownNames,
    NameFinder,
    build_passages,
    common_terms,
    signals,
    vocabulary,
)
from disprop.pipeline import Context, Step
from disprop.sectioning import split_items, whole
from disprop.sources import edgar

log = logging.getLogger(__name__)

ANNUAL_REPORTS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "report_date": pl.Date(),
}

DOCUMENTS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "sequence": pl.Int32(),
    "document": pl.String(),
    "type": pl.String(),
    "description": pl.String(),
    # "index" (EDGAR's index page), "report", "content" (an exhibit holding report text) or
    # "subsidiaries".
    "role": pl.String(),
    "size": pl.Int64(),
    "sha256": pl.String(),
}

BLOCKS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "document": pl.String(),
    # Position in the report: its documents' blocks in sequence order.
    "block": pl.Int32(),
    # The item code, such as "1A", or "whole" for a document kept whole.
    "section": pl.String(),
    "section_title": pl.String(),
    # Whether the document was split at its item headings.
    "sectioned": pl.Boolean(),
    "text": pl.String(),
    "table": pl.Boolean(),
    "bold": pl.Boolean(),
}

PASSAGES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "passage": pl.Int32(),
    "section": pl.String(),
    "heading": pl.String(),
    "first_block": pl.Int32(),
    "last_block": pl.Int32(),
    "table": pl.Boolean(),
    "text": pl.String(),
    # The filter's signals: organization names, relationship words and concentration phrases.
    "names": pl.List(pl.String()),
    "relationship": pl.List(pl.String()),
    "concentration": pl.List(pl.String()),
    "selected": pl.Boolean(),
}

SUBSIDIARIES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    "document": pl.String(),
    "name": pl.String(),
    "key": pl.String(),
}

TEXT_EXTENSIONS = (".htm", ".html", ".txt")
# Acronyms of company names are looked up only from this length, as shorter ones are ambiguous.
MIN_ACRONYM_LENGTH = 4
MIN_SHORT_FORM_LENGTH = 3
_SUBSIDIARIES = {"10-K": r"EX-21", "10-KT": r"EX-21", "20-F": r"EX-8\b"}
_CONTENT = {"10-K": r"EX-(?:13|99)\b", "10-KT": r"EX-(?:13|99)\b", "20-F": r"EX-15\b"}


def document_role(form: str, document_type: str | None, name: str) -> str | None:
    """Why a filed document is fetched, or None if it is not."""
    if document_type is None or not name.lower().endswith(TEXT_EXTENSIONS):
        return None
    kind = document_type.upper()
    if kind == form:
        return "report"
    if form in _SUBSIDIARIES and re.match(_SUBSIDIARIES[form], kind):
        return "subsidiaries"
    if form in _CONTENT and re.match(_CONTENT[form], kind):
        return "content"
    if form == "40-F" and kind.startswith("EX-") and not kind.startswith("EX-101"):
        return "content"
    return None


def corpus_reports(filings: pl.DataFrame, corpus: str, listed: set[int] | None) -> pl.DataFrame:
    """The annual reports of the corpus: the development sample's, or every Listed firm's."""
    reports = filings.filter(pl.col("form").is_in(edgar.ANNUAL_REPORT_FORMS))
    if corpus == "development":
        reports = reports.filter(
            pl.col("cik").is_in(list(development_sample.FIRMS)),
            pl.col("accepted_at")
            .dt.year()
            .is_between(
                development_sample.FIRST_ANNUAL_REPORT_YEAR, development_sample.LAST_EVENT_YEAR
            ),
        )
    else:
        reports = reports.filter(pl.col("cik").is_in(sorted(listed or ())))
    return (
        reports.select(ANNUAL_REPORTS_SCHEMA.keys())
        .unique("accession", keep="first")
        .sort("accepted_at", "accession")
    )


def _annual_reports(context: Context, corpus: str) -> pl.DataFrame:
    listed = None
    if corpus == "full":
        listed = set(
            pl.scan_parquet(context.tables.glob("universe"))
            .filter(pl.col("in_universe"))
            .select("cik")
            .unique()
            .collect()
            .get_column("cik")
            .to_list()
        )
    return corpus_reports(context.tables.read("filings"), corpus, listed)


def _report_accessions(context: Context) -> list[str]:
    reports = context.tables.read("annual_reports", [context.settings.corpus])
    return reports.get_column("accession").to_list()


def _report(context: Context, accession: str) -> dict[str, Any]:
    reports = context.tables.read("annual_reports", [context.settings.corpus])
    return reports.filter(pl.col("accession") == accession).row(0, named=True)


def _documents(context: Context, accession: str) -> pl.DataFrame:
    report = _report(context, accession)
    cik, form = report["cik"], report["form"]
    index_name = f"{accession}-index.htm"
    index = context.fetch(
        source="sec", key=f"{accession}/{index_name}", url=edgar.filing_index_url(cik, accession)
    )
    if index is None:
        raise RuntimeError(f"{accession} has no index page")
    rows = [
        {
            "cik": cik,
            "accession": accession,
            "form": form,
            "accepted_at": report["accepted_at"],
            "sequence": 0,
            "document": index_name,
            "type": "INDEX",
            "description": "EDGAR filing index",
            "role": "index",
            "size": len(index),
            "sha256": hashlib.sha256(index).hexdigest(),
        }
    ]
    for listed in edgar.parse_filing_index(decode(index)):
        role = document_role(form, listed["type"], listed["document"])
        if role is None:
            continue
        content = context.fetch(
            source="sec",
            key=f"{accession}/{listed['document']}",
            url=edgar.filing_folder_url(cik, accession) + listed["document"],
        )
        if content is None:
            log.warning("%s lists %s, which does not exist", accession, listed["document"])
            continue
        rows.append(
            {
                "cik": cik,
                "accession": accession,
                "form": form,
                "accepted_at": report["accepted_at"],
                **listed,
                "role": role,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    return pl.DataFrame(rows, schema=DOCUMENTS_SCHEMA).sort("sequence")


def _blocks(context: Context, accession: str) -> pl.DataFrame:
    """The report's documents split into sections, report first, then its content exhibits."""
    documents = context.tables.read("annual_report_documents", [accession]).sort("sequence")
    if documents.is_empty():
        return pl.DataFrame(schema=BLOCKS_SCHEMA)

    def blocks_of(role: str) -> list[tuple[str, Block]]:
        return [
            (document["document"], block)
            for document in documents.filter(pl.col("role") == role).iter_rows(named=True)
            for block in document_blocks(
                context.raw.read_bytes(document["sha256"]), document["document"]
            )
        ]

    rows: list[dict[str, Any]] = []
    report = blocks_of("report")
    sections = split_items([block for _, block in report], documents.get_column("form")[0])
    for section in sections if sections is not None else whole([block for _, block in report]):
        rows.extend(
            _row(*report[index], section.item, section.title, sectioned=sections is not None)
            for index in range(section.start, section.end)
        )
    rows.extend(
        _row(document, block, "whole", "", sectioned=False)
        for document, block in blocks_of("content")
    )
    if not rows:
        return pl.DataFrame(schema=BLOCKS_SCHEMA)
    first = documents.row(0, named=True)
    return (
        pl.DataFrame(rows)
        .with_row_index("block")
        .with_columns(
            pl.lit(first["cik"]).alias("cik"),
            pl.lit(accession).alias("accession"),
            pl.lit(first["form"]).alias("form"),
            pl.lit(first["accepted_at"]).alias("accepted_at"),
        )
        .with_columns(pl.col(name).cast(dtype) for name, dtype in BLOCKS_SCHEMA.items())
        .select(BLOCKS_SCHEMA.keys())
    )


def _row(
    document: str, block: Block, section: str, title: str, *, sectioned: bool
) -> dict[str, Any]:
    return {
        "document": document,
        "section": section,
        "section_title": title or None,
        "sectioned": sectioned,
        "text": block.text,
        "table": block.table,
        "bold": block.bold,
    }


def known_names(companies: pl.DataFrame) -> KnownNames:
    """SEC filers' names and former names, their short forms, and acronyms of listed ones."""
    full: set[str] = set()
    other: set[str] = set()
    for row in companies.select("name", "exchanges", "former_names").iter_rows(named=True):
        names = [row["name"], *(former["name"] for former in row["former_names"])]
        for name in names:
            key = normalize_name(name)
            if len(key) < 2 or key.isdigit():
                continue
            full.add(key)
            short = short_form(key)
            if short != key and len(short) >= MIN_SHORT_FORM_LENGTH:
                other.add(short)
        if row["exchanges"] and len(normalize_name(row["name"]).split()) >= 3:
            other.update(
                acronym.lower()
                for acronym in acronyms(row["name"])
                if len(acronym) >= MIN_ACRONYM_LENGTH
            )
    return KnownNames(frozenset(full), frozenset(other))


def filer_names(context: Context, documents: pl.DataFrame, cik: int) -> list[str]:
    """The filer's names: as on the filing's index page, and its SEC name and former names."""
    index = documents.filter(pl.col("role") == "index")
    names = [
        name
        for row in index.iter_rows(named=True)
        for name, _ in edgar.parse_filing_filers(decode(context.raw.read_bytes(row["sha256"])))
    ]
    company = context.tables.read("companies").filter(pl.col("cik") == cik)
    for row in company.iter_rows(named=True):
        names.append(row["name"])
        names.extend(former["name"] for former in row["former_names"])
    return names


def _passages(context: Context, accession: str) -> pl.DataFrame:
    blocks = context.tables.read("annual_report_blocks", [accession]).sort("block")
    if blocks.is_empty():
        return pl.DataFrame(schema=PASSAGES_SCHEMA)
    known = context.shared(
        "known_names", ["companies"], lambda: known_names(context.tables.read("companies"))
    )
    common = context.shared("common_terms", [], common_terms)
    rows = [
        BlockRow(row["block"], row["section"], row["text"], row["table"], row["bold"])
        for row in blocks.iter_rows(named=True)
    ]
    first = blocks.row(0, named=True)
    documents = context.tables.read("annual_report_documents", [accession])
    finder = NameFinder(
        known=known,
        common=common,
        vocabulary=vocabulary(row.text for row in rows),
        filer_names=filer_names(context, documents, first["cik"]),
        texts=[row.text for row in rows],
    )
    records = []
    for number, passage in enumerate(build_passages(rows)):
        found = signals(passage.text, passage.heading, finder)
        records.append(
            {
                "cik": first["cik"],
                "accession": accession,
                "form": first["form"],
                "accepted_at": first["accepted_at"],
                "passage": number,
                "section": passage.section,
                "heading": passage.heading,
                "first_block": passage.first_block,
                "last_block": passage.last_block,
                "table": passage.table,
                "text": passage.text,
                "names": found.names,
                "relationship": found.relationship,
                "concentration": found.concentration,
                "selected": found.selected,
            }
        )
    return pl.DataFrame(records, schema=PASSAGES_SCHEMA)


def _subsidiaries(context: Context, accession: str) -> pl.DataFrame:
    documents = context.tables.read("annual_report_documents", [accession])
    rows = [
        {
            "cik": document["cik"],
            "accession": accession,
            "accepted_at": document["accepted_at"],
            "document": document["document"],
            "name": name,
            "key": normalize_name(name),
        }
        for document in documents.filter(pl.col("role") == "subsidiaries").iter_rows(named=True)
        for name in subsidiary_names(
            document_blocks(context.raw.read_bytes(document["sha256"]), document["document"])
        )
    ]
    return (
        pl.DataFrame(rows, schema=SUBSIDIARIES_SCHEMA)
        .filter(pl.col("key") != "")
        .unique(["key"], keep="first", maintain_order=True)
    )


ANNUAL_REPORTS = Step(
    name="annual_reports",
    version="1",
    compute=_annual_reports,
    # One partition per corpus, so switching corpus never invalidates the other's partitions.
    partitions=lambda context: [context.settings.corpus],
    inputs=("filings",),
    checks=(
        checks.schema(ANNUAL_REPORTS_SCHEMA),
        checks.not_null("cik", "accession", "form", "accepted_at"),
        checks.unique("accession"),
    ),
)

ANNUAL_REPORT_DOCUMENTS = Step(
    name="annual_report_documents",
    version="2",
    compute=_documents,
    partitions=_report_accessions,
    # Volatile: filed documents never change, so a report is fetched once; the input orders runs.
    inputs=("annual_reports",),
    volatile=True,
    checks=(
        checks.schema(DOCUMENTS_SCHEMA),
        checks.not_null("accession", "document", "role", "sha256"),
        checks.unique("accession", "document"),
    ),
)

ANNUAL_REPORT_BLOCKS = Step(
    name="annual_report_blocks",
    version="1",
    compute=_blocks,
    partitions=_report_accessions,
    inputs=("annual_report_documents",),
    reads=lambda _, accession: {"annual_report_documents": [accession]},
    checks=(
        checks.schema(BLOCKS_SCHEMA),
        checks.not_null("accession", "document", "block", "section", "text"),
        checks.unique("accession", "block"),
    ),
)

ANNUAL_REPORT_PASSAGES = Step(
    name="annual_report_passages",
    # Bump when the filter or its term lists in disprop/terms change.
    version="1",
    compute=_passages,
    partitions=_report_accessions,
    inputs=("annual_report_blocks", "annual_report_documents", "companies"),
    reads=lambda _, accession: {
        "annual_report_blocks": [accession],
        "annual_report_documents": [accession],
    },
    checks=(
        checks.schema(PASSAGES_SCHEMA),
        checks.not_null("accession", "passage", "section", "text", "selected"),
        checks.unique("accession", "passage"),
    ),
)

ANNUAL_REPORT_SUBSIDIARIES = Step(
    name="annual_report_subsidiaries",
    version="1",
    compute=_subsidiaries,
    partitions=_report_accessions,
    inputs=("annual_report_documents",),
    reads=lambda _, accession: {"annual_report_documents": [accession]},
    checks=(
        checks.schema(SUBSIDIARIES_SCHEMA),
        checks.not_null("cik", "accession", "name", "key"),
        checks.unique("accession", "key"),
    ),
)

STEPS = (
    ANNUAL_REPORTS,
    ANNUAL_REPORT_DOCUMENTS,
    ANNUAL_REPORT_BLOCKS,
    ANNUAL_REPORT_PASSAGES,
    ANNUAL_REPORT_SUBSIDIARIES,
)
