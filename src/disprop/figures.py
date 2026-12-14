"""The Reported figures task: the Release kind, EPS, revenue and guidance (spec 4.1, 6.2, 6.4).

The Research model reads a masked excerpt of an Earnings Event's disclosure: the opening of each
document, where the headline shows the Release kind, the paragraphs that guide, and the tables
whose rows report earnings per share or revenue, with the rows above them that name their columns.
Each figure comes with its quote, the table row or sentence it was read from, and counts only when
the quote is found in the excerpt and contains the value as written, so a number the model invents
cannot pass; the XBRL facts filed later for the same period measure how often the right number was
read. The Release kind counts only when its quote is found.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from disprop.documents import Block
from disprop.extraction import normalize_text
from disprop.llm import Task

MAX_CHARACTERS = 24_000
# The start of each document carries the headline and the highlights.
OPENING_CHARACTERS = 3_000
# A row above a table that names it, as "Condensed Consolidated Statements of Operations".
MAX_TITLE_CHARACTERS = 200
MAX_OUTPUT_TOKENS = 6_144
SCALES = {"units": 1.0, "thousands": 1e3, "millions": 1e6, "billions": 1e9}

# Where a document's own text starts: an 8-K's first item ("Item 2.02Results" happens), or after
# the last line of a 6-K's cover page among its first blocks.
_FIRST_ITEM = re.compile(r"^Item\s*\d+\.\d{2}(?!\d)", re.IGNORECASE)
_COVER_LINE = re.compile(
    r"Form\s+(?:20|40)-F|Rule\s+101\(b\)|Rule\s+12g3-2|Indicate by check mark|"
    r"Commission File Number|For the month of|Report of Foreign Private Issuer",
    re.IGNORECASE,
)
MAX_COVER_BLOCKS = 60
# A table row reporting earnings per share, revenue or an outlook, judged by its label.
_TABLE_LABEL = re.compile(
    r"\b(?:diluted|basic|earnings per|per (?:diluted |basic |common |ordinary )?share|"
    r"per ADS|EPS|outlook|guidance)\b|^(?:total\s+)?(?:net\s+)?(?:sales|revenues?|turnover)\b",
    re.IGNORECASE,
)
# A paragraph that guides: a guidance word and an amount or a percentage.
_GUIDANCE_WORD = re.compile(
    r"\b(?:guidance|outlook|forecasts?|expects?|anticipates?|reaffirm(?:s|ed)?|"
    r"withdr(?:aws?|awn|ew))\b",
    re.IGNORECASE,
)
_AMOUNT = re.compile(r"[$\u20ac\u00a3\u00a5%]|\d\s*(?:percent|billion|million)\b", re.IGNORECASE)
# Text that states earnings per share or revenue, as releases without table markup do.
_FIGURE_TEXT = re.compile(
    r"\b(?:earnings per|per (?:diluted )?share|EPS|revenues?|net sales)\b", re.IGNORECASE
)


FigureItem = Literal["eps_diluted_gaap", "eps_adjusted", "revenue"]
FigurePeriod = Literal["quarter", "half_year", "nine_months", "full_year", "month"]
Scale = Literal["units", "thousands", "millions", "billions"]
GuidedItem = Literal[
    "revenue",
    "eps_diluted_gaap",
    "eps_adjusted",
    "gross_margin",
    "operating_margin",
    "operating_income",
    "free_cash_flow",
    "capital_expenditures",
    "other",
]
GuidanceStatus = Literal["given", "withdrawn"]
ReleaseKind = Literal["scheduled_release", "preliminary_release", "update"]


class Figure(BaseModel):
    """One reported number of the latest completed period, as one quote states it."""

    model_config = ConfigDict(extra="forbid")

    quote: str
    item: FigureItem
    period: FigurePeriod
    period_end: str
    value: str
    scale: Scale
    currency: str


class GuidanceItem(BaseModel):
    """One guided item for a coming period, or the withdrawal of its guidance."""

    model_config = ConfigDict(extra="forbid")

    quote: str
    item: GuidedItem
    label: str
    horizon: str
    horizon_period: Literal[
        "quarter_1",
        "quarter_2",
        "quarter_3",
        "quarter_4",
        "half_1",
        "half_2",
        "full_year",
        "other",
    ]
    fiscal_year: str
    horizon_end: str
    status: GuidanceStatus
    low: str
    high: str
    scale: Scale
    currency: str
    percent: bool


class ReportedFigures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind_quote: str
    release_kind: ReleaseKind
    figures: list[Figure]
    guidance: list[GuidanceItem]


SYSTEM = """You read an earnings disclosure that a company filed with the SEC. The company's names \
are replaced by [Company], its brands by [Brand 1], [Brand 2] and so on, and its ticker by \
[Ticker]. Report only what the disclosure states; never add knowledge of your own.

RELEASE KIND
- scheduled_release: the regular release of a completed fiscal period's results (a quarter, a \
half-year or a year), usually with financial statements.
- preliminary_release: results of a completed fiscal period announced before their regular \
release, often called preliminary, expected or a business update, usually as ranges or partial \
figures.
- update: no new results of a completed fiscal period, such as guidance alone, monthly or \
delivery figures, earlier periods recast, a presentation or other news.
Copy into kind_quote, character for character, the headline or sentence that shows the kind.

REPORTED FIGURES
For the most recent completed period the disclosure reports, list:
- eps_diluted_gaap: diluted earnings or loss per share as the income statement reports it under \
GAAP or IFRS, never an adjusted or non-GAAP measure; use basic and diluted when the company \
reports only one;
- eps_adjusted: the company's adjusted or non-GAAP diluted earnings per share, if it reports one;
- revenue: total revenue or net sales.
List each for every period the disclosure states it for: the quarter, and the half-year, nine \
months or full year when stated (a fourth-quarter release usually also states the full year); a \
monthly report gives the month.
Fields:
- quote: the table row or sentence that states the value, copied character for character.
- period: quarter, half_year, nine_months, full_year or month.
- period_end: the period's last day as YYYY-MM-DD, as the column header or the text states it; \
empty if not stated.
- value: the number exactly as written in the quote, from the current period's column, never \
the prior-year comparison: "1.29", "(0.27)", "90,146".
- scale: units for per-share amounts, otherwise the scale the table or text states (thousands, \
millions, billions).
- currency: its ISO code, such as USD, TWD or EUR.

GUIDANCE
List each item the disclosure guides for a coming period, and each item whose guidance it \
withdraws. Fields: quote, as above; item: revenue, eps_diluted_gaap, eps_adjusted, gross_margin, \
operating_margin, operating_income, free_cash_flow, capital_expenditures or other; label: the item \
as the disclosure names it ("adjusted EBIT"); horizon: the guided period as written ("fourth \
quarter of fiscal 2022", "full-year 2023"); horizon_period: the guided period's place in the \
company's fiscal year, quarter_1 to quarter_4, half_1 or half_2, full_year, or other for any other \
period (a month, several years, a long-term target); fiscal_year: the fiscal year that period \
belongs to as the company numbers its fiscal years, such as "2023" for "fiscal 2023" or for a \
calendar-year company's "full-year 2023", read from the rest of the disclosure when the horizon \
omits it (the "fourth quarter" in a third-quarter release of fiscal 2022 is in fiscal 2022), \
empty if the disclosure does not show it; horizon_end: the period's last day as YYYY-MM-DD when \
the disclosure shows it, else empty; status: given or withdrawn; low and high: the range's ends \
exactly as written in the quote, the same number twice for a single value, empty when withdrawn; \
scale and currency as above; percent: true for margins and other percentages.

Return empty lists when the disclosure reports no such figures or guidance."""

FIGURES_TASK = Task(
    name="reported_figures",
    version="2",
    system=SYSTEM,
    output=ReportedFigures,
    max_tokens=MAX_OUTPUT_TOKENS,
)


def body_start(blocks: Sequence[Block]) -> int:
    """Where a document's own text starts, after its cover page's boilerplate."""
    for index, block in enumerate(blocks):
        if _FIRST_ITEM.match(block.text):
            return index
    cover = [
        index
        for index, block in enumerate(blocks[:MAX_COVER_BLOCKS])
        if _COVER_LINE.search(block.text)
    ]
    return cover[-1] + 1 if cover else 0


def _tables(blocks: Sequence[Block]) -> list[tuple[int, int]]:
    """The runs of consecutive table rows, as start and end indexes."""
    runs: list[tuple[int, int]] = []
    start: int | None = None
    for index, block in enumerate([*blocks, Block("", table=False)]):
        if block.table and start is None:
            start = index
        elif not block.table and start is not None:
            runs.append((start, index))
            start = None
    return runs


def _selected(blocks: Sequence[Block], start: int) -> list[tuple[int, int]]:
    """Blocks worth reading, as (priority, index).

    The opening comes first, then guidance paragraphs, figure tables, and last other text that
    states earnings per share or revenue.
    """
    chosen: dict[int, int] = {}
    size = 0
    for index in range(start, len(blocks)):
        if size >= OPENING_CHARACTERS:
            break
        chosen[index] = 0
        size += len(blocks[index].text) + 1
    for index in range(start, len(blocks)):
        block = blocks[index]
        if not block.table and _GUIDANCE_WORD.search(block.text) and _AMOUNT.search(block.text):
            chosen.setdefault(index, 1)
    for first, end in _tables(blocks):
        if first < start:
            continue
        labels = [blocks[index].text.split(" | ")[0] for index in range(first, end)]
        if not any(_TABLE_LABEL.search(label) for label in labels):
            continue
        title = first - 1
        if title >= start and len(blocks[title].text) <= MAX_TITLE_CHARACTERS:
            chosen.setdefault(title, 2)
        for index in range(first, end):
            chosen.setdefault(index, 2)
    for index in range(start, len(blocks)):
        block = blocks[index]
        if not block.table and _FIGURE_TEXT.search(block.text) and _AMOUNT.search(block.text):
            chosen.setdefault(index, 3)
    return sorted((priority, index) for index, priority in chosen.items())


def excerpt(documents: Sequence[tuple[str, Sequence[Block]]]) -> str:
    """The parts of a disclosure that report its kind, figures and guidance, within the limit.

    The opening of every document comes first, then guidance paragraphs, figure tables and other
    figure text, each in filing order; what fits is printed in the documents' own order. A
    document starts after its cover page's boilerplate: an 8-K at its first item, a 6-K after the
    last line of its cover page.
    """
    candidates: list[tuple[int, int, int]] = []
    for number, (_, blocks) in enumerate(documents):
        candidates.extend(
            (priority, number, index) for priority, index in _selected(blocks, body_start(blocks))
        )
    kept: set[tuple[int, int]] = set()
    size = 0
    for _, number, index in sorted(candidates):
        length = len(documents[number][1][index].text) + 1
        if size + length > MAX_CHARACTERS:
            continue
        kept.add((number, index))
        size += length
    parts: list[str] = []
    for number, (description, blocks) in enumerate(documents):
        lines = [blocks[index].text for index in range(len(blocks)) if (number, index) in kept]
        if lines:
            parts.append(f"[{description}]\n" + "\n".join(lines))
    return "\n\n".join(parts)


def render(form: str, accepted: str, text: str) -> str:
    return f"Filer: [Company]\nForm: {form}, accepted {accepted}\n\n{text}"


def parse_number(text: str) -> float | None:
    """A number as written in a filing: "(0.27)" is negative, "1,019" is 1019, "NT$5.30" is 5.3."""
    cleaned = normalize_text(text).replace(" ", "")
    if not cleaned:
        return None
    negative = (cleaned.startswith("(") and cleaned.endswith(")")) or cleaned.startswith("-")
    digits = re.sub(r"[^\d.]", "", cleaned).strip(".")
    if not digits or digits.count(".") > 1 or not any(c.isdigit() for c in digits):
        return None
    value = float(digits)
    return -value if negative else value


def scaled(text: str, scale: str) -> float | None:
    value = parse_number(text)
    return None if value is None else value * SCALES.get(scale, 1.0)


def value_in_quote(value: str, quote: str) -> bool:
    """Whether a number appears in its quote as written, ignoring spaces and dash forms."""
    compact = normalize_text(value).replace(" ", "")
    return bool(compact) and compact in normalize_text(quote).replace(" ", "")


def iso_date(text: str) -> date | None:
    try:
        return date.fromisoformat(text.strip())
    except ValueError:
        return None


# The XBRL concepts that report each checkable item, in us-gaap and ifrs-full.
CHECK_CONCEPTS = {
    "eps_diluted_gaap": frozenset(
        {
            "EarningsPerShareDiluted",
            "EarningsPerShareBasicAndDiluted",
            "DilutedEarningsLossPerShare",
        }
    ),
    "revenue": frozenset(
        {
            "Revenues",
            "RevenueFromContractWithCustomerExcludingAssessedTax",
            "RevenueFromContractWithCustomerIncludingAssessedTax",
            "SalesRevenueNet",
            "SalesRevenueGoodsNet",
            "SalesRevenueServicesNet",
            "RevenuesNetOfInterestExpense",
            "Revenue",
            "RevenueFromContractsWithCustomers",
        }
    ),
}
# A period's length in days, by its kind; 52- and 53-week years and quarters fall inside.
PERIOD_DAYS = {
    "quarter": (80, 100),
    "half_year": (170, 195),
    "nine_months": (260, 285),
    "full_year": (350, 380),
}
# How far a release's period end may lie from the XBRL fact's.
PERIOD_END_TOLERANCE_DAYS = 7


def tolerance(value_text: str, scale: str) -> float:
    """Half a unit of the last digit written: 0.005 for "1.29", 50 million for "39.4" billion."""
    number = normalize_text(value_text).replace(" ", "")
    decimals = len(number.split(".")[1].rstrip(")%")) if "." in number else 0
    return 0.5 * 10 ** (-decimals) * SCALES.get(scale, 1.0)


@dataclass(frozen=True)
class Fact:
    """One XBRL fact of a Source: a value its filing reports for a period."""

    concept: str
    unit: str
    period_start: date | None
    period_end: date
    value: float
    accession: str
    filed: date


@dataclass(frozen=True)
class FigureToCheck:
    item: str
    period: str
    period_end: date | None
    value: float | None
    value_text: str
    scale: str
    currency: str
    # The disclosure's acceptance date: facts filed before it cannot be its period's report.
    accepted: date


@dataclass(frozen=True)
class FigureCheck:
    # matched, mismatched, no_fact (XBRL reports nothing for the period) or not_checkable.
    status: str
    xbrl_value: float | None = None
    xbrl_concept: str | None = None
    xbrl_accession: str | None = None


def check_figure(figure: FigureToCheck, facts: Sequence[Fact]) -> FigureCheck:
    """Compare one Reported figure with the XBRL facts filed for its period.

    The earliest filing that reports the period on or after the disclosure counts, so a later
    restatement does not hide a misread figure; for revenue, which several concepts can report,
    the value of that filing closest to the figure counts.
    """
    concepts = CHECK_CONCEPTS.get(figure.item)
    days = PERIOD_DAYS.get(figure.period)
    if concepts is None or days is None or figure.period_end is None or figure.value is None:
        return FigureCheck("not_checkable")
    period_end, value = figure.period_end, figure.value
    currency = figure.currency.upper()
    unit = f"{currency}/shares" if figure.item == "eps_diluted_gaap" else currency
    candidates = [
        fact
        for fact in facts
        if fact.concept in concepts
        and fact.unit == unit
        and fact.period_start is not None
        and days[0] <= (fact.period_end - fact.period_start).days <= days[1]
        and abs((fact.period_end - period_end).days) <= PERIOD_END_TOLERANCE_DAYS
        and fact.filed >= figure.accepted
    ]
    if not candidates:
        return FigureCheck("no_fact")
    first_filed = min(fact.filed for fact in candidates)
    closest = min(
        (fact for fact in candidates if fact.filed == first_filed),
        key=lambda fact: abs(fact.value - value),
    )
    matched = abs(closest.value - value) <= tolerance(figure.value_text, figure.scale) + 1e-9
    return FigureCheck(
        "matched" if matched else "mismatched", closest.value, closest.concept, closest.accession
    )
