"""The Shock statement task: statements split and typed in one call per window (spec 6.2-6.3).

The Research model reads a disclosure's masked narrative in windows of consecutive paragraphs and
returns each economic claim with its quote and its fields, all but Novelty, which a later call
judges against the Source's earlier statements. The quote comes before the fields, so the model
types each statement from the evidence it has just copied, and a statement counts only when its
quote is found in the window. Paragraphs of legal boilerplate (forward-looking statement warnings,
an 8-K's notice that it is furnished, signatures) are left out, and tables, which carry the
Reported figures, are not read.
"""

import re
from collections.abc import Callable, Sequence
from typing import Literal

from pydantic import BaseModel, ConfigDict

from disprop.documents import Block
from disprop.figures import body_start
from disprop.llm import Task, TruncatedOutputError

MAX_WINDOW_CHARACTERS = 12_000
# Enough for about fifty statements with low reasoning effort; the server context of 16,384
# tokens holds it with the longest window.
MAX_OUTPUT_TOKENS = 8_192

_BOILERPLATE = re.compile(
    r"forward-looking statements?|Private Securities Litigation Reform Act|undue reliance|"
    r"safe harbor|shall not be deemed|Pursuant to the requirements of the Securities Exchange|"
    r"Interactive Data File",
    re.IGNORECASE,
)


# The values of each field, shared with the Gold set's labels (disprop.gold.labels).
CounterpartyRole = Literal["customer", "supplier", "competitor", "acquirer", "acquired", "other"]
Channel = Literal[
    "demand",
    "supply",
    "input_cost",
    "pricing",
    "inventory",
    "investment",
    "financial_condition",
    "corporate_control",
    "reporting_integrity",
    "regulation",
    "idiosyncratic",
]
QuantityDirection = Literal["up", "down", "not_applicable"]
Tone = Literal["positive", "negative"]
Scope = Literal["firm_specific", "market_wide", "economy_wide"]
Timing = Literal["realized", "forward_looking"]
Magnitude = Literal["minor", "moderate", "major"]
ControlSubtype = Literal["acquired", "acquirer", "divestiture", "spin_off", "not_applicable"]


class Counterparty(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    role: CounterpartyRole


class ShockStatement(BaseModel):
    """One economic claim of the disclosure, typed by the fields of spec 6.3 but Novelty."""

    model_config = ConfigDict(extra="forbid")

    quote: str
    channel: Channel
    subject: str
    quantity_direction: QuantityDirection
    tone: Tone
    scope: Scope
    timing: Timing
    magnitude: Magnitude
    stated_change: str
    control_subtype: ControlSubtype
    counterparties: list[Counterparty]


class ShockStatements(BaseModel):
    model_config = ConfigDict(extra="forbid")

    statements: list[ShockStatement]


SYSTEM = """You split a company's disclosure, filed with the SEC, into Shock statements and type \
each one. The company's names are replaced by [Company], its brands by [Brand 1], [Brand 2] and \
so on, and its ticker by [Ticker]; [Company] is the filer. Use only what the text states; never \
add knowledge of your own.

A Shock statement is one economic claim about the filer's business: how a quantity of one \
channel below has moved, stands or is expected to move, or an event such as an acquisition, a \
restatement or a change of chief executive. A sentence with two claims, such as revenue up on \
demand and margin down on costs, gives two statements, which may quote the same sentence. Skip \
legal disclaimers, \
descriptions of what the filer does, call and webcast logistics, definitions of measures, routine \
dividend declarations at an unchanged rate, and figures repeated without a claim.

CHANNELS, with what "up" means:
- demand: demand for the filer's products, including orders, bookings, backlog, sales volumes and \
reported revenue unless the text attributes it to prices or to supply; up is more demand. \
Destocking by the filer's customers is demand down.
- supply: the filer's ability to produce or deliver; up is more capacity or availability, and \
shortages, disruptions and production cuts are down.
- input_cost: the cost of the filer's inputs, such as materials, components, labor, energy and \
freight; up is higher costs.
- pricing: the filer's selling prices; up is higher prices.
- inventory: the filer's own inventory; up is an inventory build.
- investment: the filer's capital and research spending; up is more spending.
- financial_condition: the filer's financial health: profit without a stated cause, liquidity, \
leverage, cash flow, credit ratings, and raised or cut dividends and buybacks; up is healthier.
- corporate_control: changes in ownership or perimeter; quantity_direction not_applicable, and \
control_subtype: acquired (the filer is being acquired), acquirer (the filer acquires), \
divestiture or spin_off.
- reporting_integrity: restatements, non-reliance on financial statements, material weaknesses \
or irregularities; quantity_direction not_applicable.
- regulation: regulatory burden on the filer, such as rules, tariffs, sanctions, export controls, \
withheld approvals and fines; up is more restrictive or costly.
- idiosyncratic: management changes, one-off legal items and firm-specific incidents such as a \
cyberattack or a fire; quantity_direction not_applicable.
A change in profit or margin that the text attributes to a cause is typed by that cause: a margin \
squeezed by material costs is input_cost up.

FIELDS, in this order:
- quote: text copied character for character from the window, one or two sentences, that states \
the claim.
- channel: as above.
- subject: a few words naming what the claim concerns, such as "[Brand 1] demand", "memory chip \
prices" or "full-year revenue guidance", so that statements of different disclosures about the \
same thing can be matched.
- quantity_direction: up, down or not_applicable; how the channel's quantity moves, whether or not \
that is good for the filer.
- tone: positive or negative for the filer's value.
- scope: market_wide only if the text attributes the cause to the industry, the end market, \
customers' markets or a named input market; economy_wide only if it attributes it to \
macroeconomic conditions; otherwise firm_specific.
- timing: forward_looking if the claim concerns future periods, including guidance; otherwise \
realized.
- magnitude: major if a stated change is at least 10%, a guidance midpoint moves at least 5%, or \
the text calls it significant or material; moderate if a stated change is 3% to 10%; otherwise \
minor.
- stated_change: the change or level the quote states, exactly as written ("up 22%", "$6.70 \
billion"); empty if none.
- control_subtype: for corporate_control as above; otherwise not_applicable.
- counterparties: each other company the quote names, exactly as written, with its role toward \
the filer: customer, supplier, competitor, acquirer (acquiring the filer or one of its units), \
acquired (being acquired by the filer) or other; an empty list if the quote names none.

Return an empty list when the window states no such claim."""

STATEMENT_TASK = Task(
    name="shock_statements",
    version="1",
    system=SYSTEM,
    output=ShockStatements,
    max_tokens=MAX_OUTPUT_TOKENS,
)


def narrative(documents: Sequence[tuple[str, Sequence[Block]]]) -> list[tuple[str, str]]:
    """Each document's narrative paragraphs, as (description, text), in filing order.

    Tables and cover pages are left out, and so are paragraphs of legal boilerplate.
    """
    return [
        (description, block.text)
        for description, blocks in documents
        for block in blocks[body_start(blocks) :]
        if not block.table and not _BOILERPLATE.search(block.text)
    ]


def windows(paragraphs: Sequence[tuple[str, str]]) -> list[list[tuple[str, str]]]:
    """Consecutive paragraphs grouped up to the window size; a longer paragraph stands alone."""
    grouped: list[list[tuple[str, str]]] = []
    size = 0
    for paragraph in paragraphs:
        if not grouped or size + len(paragraph[1]) > MAX_WINDOW_CHARACTERS:
            grouped.append([])
            size = 0
        grouped[-1].append(paragraph)
        size += len(paragraph[1]) + 1
    return grouped


def window_text(window: Sequence[tuple[str, str]]) -> str:
    """A window as the model reads it, each document's paragraphs under its description."""
    parts: list[str] = []
    current: str | None = None
    for description, text in window:
        if description != current:
            parts.append(f"[{description}]")
            current = description
        parts.append(text)
    return "\n".join(parts)


def render(form: str, items: Sequence[str], accepted: str, text: str) -> str:
    listed = f"; items {', '.join(items)}" if items else ""
    return f"Filer: [Company]\nForm: {form}{listed}, accepted {accepted}\n\n{text}"


def split_statements(
    run: Callable[[Sequence[tuple[str, str]]], ShockStatements],
    window: Sequence[tuple[str, str]],
) -> list[tuple[Sequence[tuple[str, str]], ShockStatements]]:
    """A window's statements, or its halves' when its output is cut off at the token budget.

    A single paragraph that still outgrows the budget fails loudly rather than losing statements.
    """
    try:
        return [(window, run(window))]
    except TruncatedOutputError as error:
        if len(window) == 1:
            raise TruncatedOutputError(f"one paragraph: {error}") from error
    middle = len(window) // 2
    return [
        result
        for half in (window[:middle], window[middle:])
        for result in split_statements(run, half)
    ]
