"""Event disclosures of the corpus: 8-K Events and 6-K reports, their documents and screens.

Each filing is its own partition. An 8-K's documents are its body and its press-release exhibits
(Exhibit 99), and a 6-K's are its cover and every text exhibit, since a foreign issuer's earnings
release is usually an exhibit. The filing's index page is kept as a document too, because it names
the filer as it was called when it filed, which SEC's current company data does not.

Two keyword screens shrink the Research model's classification work at high recall (spec 4.1 and
6.6): a 6-K is a candidate Earnings Event when it names a period, a month included, or guidance,
and reports results such as revenue, earnings or deliveries; an 8-K is a candidate CEO or CFO
change when it names one of those offices, which matters for the 8-Ks whose only material item is
5.02. The screens also record the date each disclosure states for its release, which times it:
a 6-K's dateline ("HSINCHU, Taiwan, R.O.C. - March 10, 2022 -"), and the date an 8-K's Item 2.02
gives for its results ("On May 3, 2022, the Company issued a press release"), since the cover's
date is that of the earliest event the 8-K reports, which can be another item's.
"""

import datetime as dt
import hashlib
import logging
import re
from collections.abc import Iterator
from typing import Any

import polars as pl

from disprop import checks, development_sample
from disprop.documents import Block, decode, document_blocks
from disprop.gold import corpus as gold_corpus
from disprop.pipeline import Context, Step
from disprop.sources import edgar
from disprop.steps.annual_reports import (
    TEXT_EXTENSIONS,
    corpus_reads,
    listed_filers,
    with_live_filings,
)
from disprop.steps.sec import fetch_filing_index
from disprop.tables import Rows

log = logging.getLogger(__name__)

DISCLOSURES_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # "earnings" or "material" for an 8-K Event; null for a 6-K until it is classified.
    "event_class": pl.String(),
    "needs_classification": pl.Boolean(),
    # An 8-K's items; null for a 6-K, which has none.
    "items": pl.List(pl.String()),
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
    "size": pl.Int64(),
    "sha256": pl.String(),
}

SCREENS_SCHEMA: dict[str, pl.DataType] = {
    "cik": pl.Int64(),
    "accession": pl.String(),
    "form": pl.String(),
    "accepted_at": pl.Datetime("us", "UTC"),
    # "earnings_event" for a 6-K, "officer_change" for an 8-K.
    "screen": pl.String(),
    "passed": pl.Boolean(),
    "matches": pl.List(pl.String()),
    # The date the disclosure states for its release: a 6-K's dateline, or for an 8-K with Item
    # 2.02 the release date of its results (`earnings_release_date`); null if it states none.
    "stated_date": pl.Date(),
}

SIX_K_FORMS = ("6-K", "6-K/A")
# The 8-K item under which a filer furnishes its results.
EARNINGS_ITEM = "2.02"
_EXHIBIT = re.compile(r"^EX-99", re.IGNORECASE)
# The document type of a filing's EDGAR index page among its documents.
INDEX_TYPE = "INDEX"
PERIOD = re.compile(
    r"\b(?:(?:first|second|third|fourth|1st|2nd|3rd|4th)[- ]quarter|Q[1-4]|[1-4]Q\s?\d{2}|"
    r"(?:full|fiscal|financial)[- ]year|half[- ]year|first half|second half|interim|"
    r"(?:three|six|nine|twelve) months ended|quarter ended|year ended|H[12])\b",
    re.IGNORECASE,
)
_MONTH = (
    r"(?:January|February|March|April|May|June|July|August|September|October|November|December)"
)
# Monthly figures, as TSMC's "February 2022 Revenue Report" and "revenue for February 2022" or
# "delivered 9,985 vehicles in March 2022".
MONTHLY = re.compile(
    rf"\b(?:{_MONTH}(?: and {_MONTH})? \d{{4}} (?:net )?(?:revenue|sales|deliver(?:y|ies))|"
    rf"(?:revenue|sales|deliver(?:y|ies|ed)|results)\b[^.]{{0,60}}?\b(?:for|in) "
    rf"(?:the month of )?{_MONTH}|monthly)\b",
    re.IGNORECASE,
)
GUIDANCE = re.compile(r"\b(?:guidance|outlook|forecast)\b", re.IGNORECASE)
_MONTH_NUMBERS = {
    name: number
    for number, names in enumerate(
        (
            ("january", "jan"), ("february", "feb"), ("march", "mar"), ("april", "apr"),
            ("may",), ("june", "jun"), ("july", "jul"), ("august", "aug"),
            ("september", "sept", "sep"), ("october", "oct"), ("november", "nov"),
            ("december", "dec"),
        ),
        start=1,
    )
    for name in names
}  # fmt: skip
_MONTH_NAME = "|".join(sorted(_MONTH_NUMBERS, key=len, reverse=True))
# A press release's dateline: a date after a place name's comma or a dash and followed by a dash,
# optionally after a wire service, as in "VELDHOVEN, the Netherlands, April 20, 2022 -" or
# "AURORA, Ontario, Nov. 4, 2022 /PRNewswire/ -"; a table cell such as "[issued: 300,614,178;
# December 31, 2020 - 300,527,416]" is not one.
DATELINE = re.compile(
    r"(?<=[,\u2013\u2014-] )"
    rf"(?:(?P<month>{_MONTH_NAME})\.? (?P<day>\d{{1,2}}),? (?P<year>(?:19|20)\d{{2}})|"
    rf"(?P<day_first>\d{{1,2}}) (?P<month_second>{_MONTH_NAME})\.? "
    rf"(?P<year_second>(?:19|20)\d{{2}}))"
    r"\s*(?:\([^)\n]{0,40}\)\s*|/[^/\n]{0,40}/\s*)?[-\u2013\u2014]",
    re.IGNORECASE,
)
# A written date, as "May 3, 2022", "Nov. 4, 2022", "May 3rd, 2022" or "4 November 2022".
WRITTEN_DATE = re.compile(
    rf"\b(?:(?P<month>{_MONTH_NAME})\.? (?P<day>\d{{1,2}})(?:st|nd|rd|th)?,? "
    rf"(?P<year>(?:19|20)\d{{2}})|(?P<day_first>\d{{1,2}}) (?P<month_second>{_MONTH_NAME})\.? "
    rf"(?P<year_second>(?:19|20)\d{{2}}))\b",
    re.IGNORECASE,
)
# An 8-K's item heading, as "Item 2.02 Results of Operations" or "Items 2.02 and 7.01.", whose
# items are the numbers in its first characters.
ITEM_HEADING = re.compile(r"^[\W_]*Items?\s*\d{1,2}\.\d{2}", re.IGNORECASE)
# A heading's title can follow its number without a space, as in "Item 2.02Results".
_ITEM_NUMBER = re.compile(r"(?<!\d)\d{1,2}\.\d{2}(?!\d)")
_HEADING_ITEMS_CHARACTERS = 40
# A heading line is short; a longer block that opens with an item is the item's text run on.
_HEADING_CHARACTERS = 120
# Words of a paragraph that says when results were made public.
RELEASE_WORDS = re.compile(
    r"\b(?:press release|news release|earnings release|earnings call|conference call|webcast|"
    r"presentation|letter to (?:share|stock)holders|issued|released|announced|announcing|"
    r"reported|published|posted|made available|disseminated|distributed)\b",
    re.IGNORECASE,
)
# Item 2.02 states its release date within the ten days before acceptance, which holds four
# sessions and a long weekend, while the period's end and the release's other dates seldom fall in.
RELEASE_DATE_DAYS = 10
RESULTS = re.compile(
    r"\b(?:net (?:income|revenue|revenues|sales|profit|loss|earnings)|revenues?|net sales|"
    r"earnings per (?:share|ADS|ordinary share)|EPS|gross (?:margin|profit)|"
    r"operating (?:income|profit|margin|result)|EBIT(?:DA)?|financial results|results|"
    r"deliver(?:y|ies|ed))\b",
    re.IGNORECASE,
)
OFFICER = re.compile(
    r"\b(?:chief executive officer|chief financial officer|principal executive officer|"
    r"principal financial officer|CEO|CFO|co-chief executive|interim chief)\b",
    re.IGNORECASE,
)

# The live corpus reaches this far back: the last eight quarterly results of a Source, whose
# reactions are features of its next one, and the earlier statements its Novelty is judged by.
LIVE_SPAN = dt.timedelta(days=800)


def corpus_disclosures(
    event_filings: pl.DataFrame,
    filings: pl.DataFrame,
    corpus: str,
    filers: pl.DataFrame | None = None,
) -> pl.DataFrame:
    """The corpus's 8-K Events and 6-K reports: the development sample's with the year before its
    Events for context, or those `filers` names (`cik`, `accession`): the Gold set's sampled
    disclosures or every Listed firm's."""
    six_k = filings.filter(pl.col("form").is_in(SIX_K_FORMS)).select(
        "cik",
        "accession",
        "form",
        "accepted_at",
        pl.lit(None, pl.String).alias("event_class"),
        pl.lit(True).alias("needs_classification"),
        pl.lit(None, pl.List(pl.String)).alias("items"),
    )
    eight_k = event_filings.select(
        "cik",
        "accession",
        pl.lit("8-K").alias("form"),
        "accepted_at",
        "event_class",
        "needs_classification",
        "items",
    )
    disclosures = pl.concat([eight_k, six_k])
    if corpus == "development":
        disclosures = disclosures.filter(
            pl.col("cik").is_in(list(development_sample.FIRMS)),
            pl.col("accepted_at")
            .dt.year()
            .is_between(
                development_sample.FIRST_DISCLOSURE_YEAR, development_sample.LAST_EVENT_YEAR
            ),
        )
    elif filers is not None:
        disclosures = disclosures.join(
            filers.select("cik", "accession"), on=["cik", "accession"], how="semi"
        )
    return (
        disclosures.sort("accession", "cik")
        .unique("accession", keep="first", maintain_order=True)
        .sort("accepted_at", "accession")
        .cast(pl.Schema(DISCLOSURES_SCHEMA))
    )


def _dates(pattern: re.Pattern[str], text: str) -> Iterator[dt.date]:
    """The valid dates a date pattern (`DATELINE` or `WRITTEN_DATE`) finds in a text, in order."""
    for match in pattern.finditer(text):
        month = match.group("month") or match.group("month_second")
        day = match.group("day") or match.group("day_first")
        year = match.group("year") or match.group("year_second")
        try:
            yield dt.date(int(year), _MONTH_NUMBERS[month.lower()], int(day))
        except ValueError:
            continue


def stated_date(text: str) -> dt.date | None:
    """The date of the first dateline in a disclosure's text, if any."""
    return next(_dates(DATELINE, text), None)


def written_dates(text: str) -> list[dt.date]:
    """The valid dates written out in a text, in order."""
    return list(_dates(WRITTEN_DATE, text))


def _heading_items(text: str) -> list[str] | None:
    """The items an 8-K heading names, or None for a block that is not one."""
    if not ITEM_HEADING.match(text):
        return None
    return _ITEM_NUMBER.findall(text[:_HEADING_ITEMS_CHARACTERS])


def item_paragraphs(blocks: list[Block], item: str) -> list[str]:
    """The paragraphs under each heading of an 8-K item, its heading block first.

    Headings that follow it directly share its text, as in "Item 2.02 ..." over "Item 7.01 ..."
    over one paragraph, and a table of contents gives a heading with no paragraphs.
    """
    paragraphs: list[str] = []
    index = 0
    while index < len(blocks):
        items = _heading_items(blocks[index].text)
        index += 1
        if items is None or item not in items:
            continue
        paragraphs.append(blocks[index - 1].text)
        while index < len(blocks) and len(blocks[index].text) < _HEADING_CHARACTERS:
            if _heading_items(blocks[index].text) is None:
                break
            index += 1
        while index < len(blocks) and _heading_items(blocks[index].text) is None:
            paragraphs.append(blocks[index].text)
            index += 1
    return paragraphs


def earnings_release_date(
    body: list[Block], releases: list[str], accepted: dt.date
) -> dt.date | None:
    """The date an 8-K states for the release of its results, if it states one.

    An 8-K's cover gives the date of the earliest event it reports, which is another item's when
    the results come with an agreement, an officer change or a shareholder vote, so the release
    date is read from the first paragraph of Item 2.02 that names a release and a date of the ten
    days up to acceptance ("On May 3, 2022, the Company issued a press release"), else from the
    dateline of its first press release (`releases`, the texts of its Exhibit 99 documents).
    An 8-K without an Item 2.02 heading states none.
    """
    paragraphs = item_paragraphs(body, EARNINGS_ITEM)
    if not paragraphs:
        return None
    earliest = accepted - dt.timedelta(days=RELEASE_DATE_DAYS)
    for paragraph in paragraphs:
        if not RELEASE_WORDS.search(paragraph):
            continue
        dates = [date for date in written_dates(paragraph) if earliest <= date <= accepted]
        if dates:
            return dates[0]
    return next((date for text in releases if (date := stated_date(text)) is not None), None)


def _disclosures(context: Context, corpus: str) -> pl.DataFrame:
    event_filings = context.tables.read("event_filings")
    filings = context.tables.read("filings")
    if corpus == "gold":
        filers = gold_corpus.disclosure_filers(context.tables.read("gold_sample"))
        return corpus_disclosures(event_filings, filings, corpus, filers)
    if corpus == "live":
        filings = with_live_filings(context, filings)
        filings = filings.filter(
            pl.col("accepted_at") >= pl.col("accepted_at").max() - pl.lit(LIVE_SPAN)
        )
    if corpus in ("full", "live"):
        candidates = filings.filter(pl.col("form").is_in(["8-K", *SIX_K_FORMS]))
        filers = listed_filers(context.tables, candidates)
        return corpus_disclosures(event_filings, filings, corpus, filers)
    return corpus_disclosures(event_filings, filings, corpus)


def _accessions(context: Context) -> list[str]:
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    return disclosures.get_column("accession").to_list()


def disclosure_row(context: Context, accession: str) -> Rows:
    """The corpus's row of one disclosure, which is what a partition of it reads of the table."""
    return Rows.of(partitions=[context.settings.corpus], where={"accession": accession})


def disclosure(context: Context, accession: str) -> dict[str, Any]:
    """A disclosure's row of the corpus."""
    rows = context.tables.select("disclosures", disclosure_row(context, accession))
    return rows.row(0, named=True)


def disclosure_lookup(context: Context) -> dict[str, dict[str, Any]]:
    """The corpus's disclosures by accession, for declaring what each partition reads."""

    def build() -> dict[str, dict[str, Any]]:
        disclosures = context.tables.read("disclosures", [context.settings.corpus])
        return {row["accession"]: row for row in disclosures.iter_rows(named=True)}

    return context.shared(f"disclosures/{context.settings.corpus}", ["disclosures"], build)


def wanted(form: str, document_type: str | None, name: str) -> bool:
    """An 8-K's body and press releases; a 6-K's cover and every text exhibit."""
    if document_type is None or not name.lower().endswith(TEXT_EXTENSIONS):
        return False
    kind = document_type.upper()
    if kind == form or kind.startswith(form):
        return True
    if form in SIX_K_FORMS:
        return kind.startswith("EX-") and not kind.startswith("EX-101")
    return bool(_EXHIBIT.match(kind))


def _documents(context: Context, accession: str) -> pl.DataFrame:
    disclosures = context.tables.read("disclosures", [context.settings.corpus])
    return filing_documents(
        context, disclosures.filter(pl.col("accession") == accession).row(0, named=True)
    )


def filing_documents(context: Context, filing: dict[str, Any]) -> pl.DataFrame:
    """A disclosure's documents, fetched once into the raw store: its index page, then the
    documents `wanted` keeps. `filing` holds its CIK, accession, form and acceptance time."""
    cik, form, accession = filing["cik"], filing["form"], filing["accession"]
    index_name = f"{accession}-index.htm"
    index = fetch_filing_index(context, cik, accession, filing["accepted_at"])
    rows: list[dict[str, Any]] = [
        {
            "cik": cik,
            "accession": accession,
            "form": form,
            "accepted_at": filing["accepted_at"],
            "sequence": 0,
            "document": index_name,
            "type": INDEX_TYPE,
            "description": "EDGAR filing index",
            "size": len(index),
            "sha256": hashlib.sha256(index).hexdigest(),
        }
    ]
    for listed in edgar.parse_filing_index(decode(index)):
        if not wanted(form, listed["type"], listed["document"]):
            continue
        content = context.fetch(
            source="sec",
            key=f"{accession}/{listed['document']}",
            url=edgar.filing_folder_url(cik, accession) + listed["document"],
        )
        if content is None:
            continue
        rows.append(
            {
                "cik": cik,
                "accession": accession,
                "form": form,
                "accepted_at": filing["accepted_at"],
                **listed,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
        )
    return pl.DataFrame(rows, schema=DOCUMENTS_SCHEMA).sort("sequence")


def screen(form: str, text: str) -> tuple[str, bool, list[str]]:
    """The keyword screen of a disclosure that needs classification, with its matches."""
    if form in SIX_K_FORMS:
        periods = sorted(
            {
                match.group().lower()
                for pattern in (PERIOD, MONTHLY)
                for match in pattern.finditer(text)
            }
        )
        guidance = sorted({match.group().lower() for match in GUIDANCE.finditer(text)})
        results = sorted({match.group().lower() for match in RESULTS.finditer(text)})
        passed = bool((periods or guidance) and results)
        return "earnings_event", passed, periods + guidance + results
    offices = sorted({match.group().lower() for match in OFFICER.finditer(text)})
    return "officer_change", bool(offices), offices


def filer_name(context: Context, accession: str, cik: int) -> str:
    """The filer's name as of the filing, from the filing's index page."""
    documents = context.tables.read("disclosure_documents", [accession])
    filers = [
        (name, filer)
        for row in documents.filter(pl.col("type") == INDEX_TYPE).iter_rows(named=True)
        for name, filer in edgar.parse_filing_filers(decode(context.raw.read_bytes(row["sha256"])))
    ]
    named = [name for name, filer in filers if filer == cik] or [name for name, _ in filers]
    return named[0] if named else str(cik)


def _content(documents: pl.DataFrame) -> pl.DataFrame:
    return documents.filter(pl.col("type") != INDEX_TYPE)


def disclosure_blocks(context: Context, accession: str) -> list[tuple[str, list[Block]]]:
    """Each document of a disclosure in filing order, the index page aside: description, blocks."""
    documents = _content(context.tables.read("disclosure_documents", [accession])).sort("sequence")
    return [
        (
            document["description"] or document["type"] or document["document"],
            document_blocks(context.raw.read_bytes(document["sha256"]), document["document"]),
        )
        for document in documents.iter_rows(named=True)
    ]


def _screens(context: Context, accession: str) -> pl.DataFrame:
    documents = _content(context.tables.read("disclosure_documents", [accession])).sort("sequence")
    if documents.is_empty():
        return pl.DataFrame(schema=SCREENS_SCHEMA)
    filing = documents.row(0, named=True)
    form = filing["form"]
    typed = [
        (
            (document["type"] or "").upper(),
            document_blocks(context.raw.read_bytes(document["sha256"]), document["document"]),
        )
        for document in documents.iter_rows(named=True)
    ]
    texts = ["\n".join(block.text for block in blocks) for _, blocks in typed]
    text = "\n".join(texts)
    kind, passed, matches = screen(form, text)
    if form in SIX_K_FORMS:
        stated = stated_date(text)
    else:
        body = [block for type_, blocks in typed if type_.startswith(form) for block in blocks]
        releases = [
            content
            for (type_, _), content in zip(typed, texts, strict=True)
            if _EXHIBIT.match(type_)
        ]
        accepted = filing["accepted_at"].astimezone(edgar.EASTERN).date()
        stated = earnings_release_date(body, releases, accepted)
    row = {
        "cik": filing["cik"],
        "accession": accession,
        "form": form,
        "accepted_at": filing["accepted_at"],
        "screen": kind,
        "passed": passed,
        "matches": matches,
        "stated_date": stated,
    }
    return pl.DataFrame([row], schema=SCREENS_SCHEMA)


DISCLOSURES = Step(
    name="disclosures",
    version="3",
    compute=_disclosures,
    partitions=lambda context: [context.settings.corpus],
    inputs=("event_filings", "filings", "live_filings", "universe", "gold_sample"),
    reads=corpus_reads,
    checks=(
        checks.schema(DISCLOSURES_SCHEMA),
        checks.not_null("cik", "accession", "form", "accepted_at"),
        checks.unique("accession"),
    ),
)

DISCLOSURE_DOCUMENTS = Step(
    name="disclosure_documents",
    version="2",
    compute=_documents,
    partitions=_accessions,
    # Volatile: filed documents never change, so a filing is fetched once; the input orders runs.
    inputs=("disclosures",),
    volatile=True,
    checks=(
        checks.schema(DOCUMENTS_SCHEMA),
        checks.not_null("accession", "document", "sha256"),
        checks.unique("accession", "document"),
    ),
)

DISCLOSURE_SCREENS = Step(
    name="disclosure_screens",
    # Bump when a screen's keywords or the rules of a stated date change.
    version="5",
    compute=_screens,
    partitions=_accessions,
    inputs=("disclosure_documents",),
    reads=lambda _, accession: {"disclosure_documents": [accession]},
    checks=(
        checks.schema(SCREENS_SCHEMA),
        checks.not_null("accession", "screen", "passed"),
    ),
)

STEPS = (DISCLOSURES, DISCLOSURE_DOCUMENTS, DISCLOSURE_SCREENS)
