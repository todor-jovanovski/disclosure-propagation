"""The Link extraction task: prompt, output schema and quote verification (spec 5.1 and 5.3).

The Research model reads a window of consecutive candidate passages from one annual report and
returns the Link records and Unnamed dependencies between the filer and its counterparties, each
with the number of its passage and a quote. A record counts only when its quote and its
counterparty's name appear verbatim in that passage, after whitespace, quote marks and dashes
are normalized, so a record the model invents or paraphrases is dropped.
"""

import re
import unicodedata
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task

# A window holds consecutive candidate passages up to this size, so the instructions are sent
# once per window rather than once per passage.
MAX_WINDOW_CHARACTERS = 6_000
MAX_WINDOW_PASSAGES = 8
MIN_QUOTE_LENGTH = 12


class LinkRecord(BaseModel):
    """One relationship between the filer and a named counterparty, as one passage states it.

    The fields are defined in the task's instructions, which the schema does not repeat.
    """

    model_config = ConfigDict(extra="forbid")

    passage: int
    counterparty: str
    role: Literal["customer", "supplier", "competitor"]
    flow: Literal["goods", "services", "ip_license", "distribution", "unknown", "not_applicable"]
    revenue_share: float | None
    supplier_dependency: Literal[
        "largest_customer", "significant_customer", "mentioned", "not_applicable"
    ]
    customer_dependency: Literal[
        "sole_source", "limited_sources", "one_of_several", "mentioned", "not_applicable"
    ]
    specificity: Literal["specific", "generic", "unknown", "not_applicable"]
    prominence: Literal["principal", "listed", "not_applicable"]
    quote: str


class UnnamedDependency(BaseModel):
    """A disclosed reliance on a counterparty whose identity the passage does not disclose."""

    model_config = ConfigDict(extra="forbid")

    passage: int
    role: Literal["customer", "supplier"]
    label: str
    share: float | None
    share_of: Literal["revenue", "purchases", "receivables", "other", "not_stated"]
    quote: str


class LinkExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    links: list[LinkRecord]
    unnamed_dependencies: list[UnnamedDependency]


SYSTEM = """You extract company relationships from passages of one company's annual report.
The company that filed the report is the filer. Extract only what the passages state; never add \
knowledge of your own.

Extract a Link record for every relationship between the filer and a named counterparty of these \
types:
- Supply: goods, services, licensed intellectual property or distribution flow from a Supplier to \
a Customer. If the filer sells to the counterparty, its role is "customer"; if the filer buys \
from it, its role is "supplier". Contract manufacturers, foundries, distributors, resellers and \
licensees are Supply relationships.
- Competition: the counterparty sells into the same market as the filer; its role is \
"competitor".
Do not extract lenders, banks, underwriters, auditors, investors, acquirers or acquired \
companies, joint venture partners as such, regulators, standard bodies, or relationships between \
two other companies. A counterparty is a named organization; units of the filer are not \
counterparties.

Fields of a Link record:
- passage: the number in brackets of the passage that states the relationship.
- counterparty: the name exactly as written in that passage.
- flow: goods, services, ip_license or distribution; unknown if not said; not_applicable for \
competitors.
- revenue_share: the percentage of the Supplier's revenue that comes from the Customer, only if \
stated as a number; otherwise null.
- supplier_dependency (how much the Supplier relies on the Customer): largest_customer if called \
the largest customer, significant_customer if called significant, major or key or if a revenue \
share is stated, otherwise mentioned; not_applicable for competitors.
- customer_dependency (how much the Customer relies on the Supplier): sole_source if it is the \
sole or single source, limited_sources if one of a limited number or few sources, one_of_several \
if one of several or many sources, otherwise mentioned; not_applicable for competitors.
- specificity: specific if the passage calls the input custom, proprietary, sole or single \
source, from a qualified supplier, subject to lengthy qualification, or designed for the \
Customer; generic if commodity, standard, readily available or from multiple sources; otherwise \
unknown; not_applicable for competitors.
- prominence: for competitors, principal if named as a principal, main, primary or key \
competitor, otherwise listed; not_applicable for Supply.
- quote: the shortest span copied character for character from the passage, at most one \
sentence, that states the relationship and names the counterparty.

Extract an Unnamed dependency when a passage discloses reliance on a customer or supplier \
without naming it, as "Customer A accounted for 17% of revenue" or "one customer accounted for \
more than 10% of net sales": role, the label the passage uses, the stated percentage and what it \
is a share of, and a quote. A general statement that the filer depends on suppliers is not an \
Unnamed dependency.

Return empty lists when the passages state no such relationship."""

LINK_TASK = Task(name="link_extraction", version="1", system=SYSTEM, output=LinkExtraction)


@dataclass(frozen=True)
class WindowPassage:
    number: int
    section: str
    heading: str | None
    text: str


def windows(passages: Sequence[WindowPassage]) -> list[list[WindowPassage]]:
    """Consecutive passages grouped up to the window limits."""
    grouped: list[list[WindowPassage]] = []
    size = 0
    for passage in passages:
        full = grouped and (
            size + len(passage.text) > MAX_WINDOW_CHARACTERS
            or len(grouped[-1]) == MAX_WINDOW_PASSAGES
        )
        if not grouped or full:
            grouped.append([])
            size = 0
        grouped[-1].append(passage)
        size += len(passage.text)
    return grouped


def render(filer: str, report: str, window: Sequence[WindowPassage]) -> str:
    """The user message: the filer, the report and the numbered passages with their places."""
    lines = [f"Filer: {filer}", f"Report: {report}"]
    for passage in window:
        place = f"Section {passage.section}"
        if passage.heading:
            place += f", under the heading {passage.heading!r}"
        lines.append(f"\n[{passage.number}] ({place})\n{passage.text}")
    return "\n".join(lines)


def normalize_text(text: str) -> str:
    """Text as quotes are compared: plain quote marks and dashes, single spaces."""
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"[\u2018\u2019\u201a\u201b\u2032]", "'", text)
    text = re.sub(r"[\u201c\u201d\u201e\u201f\u2033]", '"', text)
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


def verified(quote: str, passage: str) -> bool:
    """Whether a quote appears verbatim in its passage."""
    quote = normalize_text(quote)
    return len(quote) >= MIN_QUOTE_LENGTH and quote in normalize_text(passage)


def names_in(name: str, passage: str) -> bool:
    """Whether a counterparty's name appears in its passage, ignoring case."""
    name = normalize_text(name).casefold()
    return bool(name) and name in normalize_text(passage).casefold()
