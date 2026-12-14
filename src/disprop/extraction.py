"""The Link extraction task: prompt, output schema and quote verification (spec 5.1 and 5.3).

The Research model reads a window of consecutive candidate passages from one annual report and
returns the Link records and Unnamed dependencies between the filer and its counterparties, each
with the number of its passage and a quote. A record counts only when its quote and its
counterparty's name appear verbatim in that passage, after whitespace, quote marks and dashes
are normalized, so a record the model invents or paraphrases is dropped. A quote may join
fragments with an ellipsis, as a list's lead-in and one of its names, and each fragment must then
appear in the passage in the order quoted.
"""

import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task, TruncatedOutputError

# A window holds consecutive candidate passages up to this size, so the instructions are sent
# once per window rather than once per passage.
MAX_WINDOW_CHARACTERS = 6_000
MAX_WINDOW_PASSAGES = 8
# The longest fragment of a quote must have at least this many characters.
MIN_QUOTE_LENGTH = 12
# Enough for about a hundred records with low reasoning effort; a server context of 16,384
# tokens holds it with the longest window's input.
MAX_OUTPUT_TOKENS = 8_192


# The values of each field, shared with the Gold set's labels (disprop.gold.labels).
Role = Literal["customer", "supplier", "competitor"]
Flow = Literal["goods", "services", "ip_license", "distribution", "unknown", "not_applicable"]
SupplierDependency = Literal[
    "largest_customer", "significant_customer", "mentioned", "not_applicable"
]
CustomerDependency = Literal[
    "sole_source", "limited_sources", "one_of_several", "mentioned", "not_applicable"
]
Specificity = Literal["unknown", "specific", "generic", "not_applicable"]
Prominence = Literal["principal", "listed", "not_applicable"]
UnnamedRole = Literal["customer", "supplier"]
ShareOf = Literal["revenue", "purchases", "receivables", "other", "not_stated"]


class LinkRecord(BaseModel):
    """One relationship between the filer and a named counterparty, as one passage states it.

    The fields are defined in the task's instructions, which the schema does not repeat. The quote
    comes before the attributes, so the model reads them from the evidence it has just copied.
    """

    model_config = ConfigDict(extra="forbid")

    passage: int
    counterparty: str
    role: Role
    quote: str
    flow: Flow
    revenue_share: float | None
    supplier_dependency: SupplierDependency
    customer_dependency: CustomerDependency
    specificity: Specificity
    prominence: Prominence


class UnnamedDependency(BaseModel):
    """A disclosed reliance on a counterparty whose identity the passage does not disclose."""

    model_config = ConfigDict(extra="forbid")

    passage: int
    role: UnnamedRole
    label: str
    quote: str
    share: float | None
    share_of: ShareOf


class LinkExtraction(BaseModel):
    model_config = ConfigDict(extra="forbid")

    links: list[LinkRecord]
    unnamed_dependencies: list[UnnamedDependency]


SYSTEM = """You extract company relationships from passages of one company's annual report.
The company that filed the report is the filer. Extract only what the passages state; never add \
knowledge of your own.

LINK RECORDS
Extract a Link record for each named counterparty in each passage that states one of these \
relationships between the counterparty and the filer:
- Supply: goods, services, licensed intellectual property or distribution flow from a Supplier to \
a Customer. If the filer sells to the counterparty, its role is "customer"; if the filer buys \
from it, its role is "supplier". Contract manufacturers, foundries, licensees, and distributors, \
resellers or retailers of the filer's products are Supply relationships.
- Competition: the counterparty sells into the same market as the filer; its role is \
"competitor".
A counterparty with two roles, such as a supplier that also competes with the filer, gets one \
record for each role. Skip relationships that the passage says have ended or that are only \
planned, possible or hypothetical.
Do not extract lenders, banks, underwriters, auditors, investors, acquirers or acquired \
companies, joint venture partners as such, regulators, standard bodies, or relationships between \
two other companies. A counterparty is a named organization: the filer's own units, industries \
and unnamed groups such as "automotive manufacturers" are not counterparties.

Fields of a Link record:
- passage: the number in brackets of the passage.
- counterparty: the name exactly as written in that passage.
- role: customer, supplier or competitor, as defined above.
- quote: text copied character for character from the passage, at most one sentence, that states \
the relationship and names the counterparty. When the name is far from the words that state the \
relationship, as in a list, copy both parts and join them with " ... ", as in "Our key customers \
include ... Bose".
- flow, what the Supplier provides:
  goods: products, parts, materials or equipment that the Customer uses or builds into its own \
products, including products a contract manufacturer or foundry makes for it (aerostructures for \
an aircraft maker, chips for a phone maker, chipmaking equipment for a chipmaker);
  services: work the Supplier performs for the Customer (logistics, cloud computing, software as \
a service, engineering, maintenance, pharmacy benefit management);
  ip_license: patents, technology, software or brands licensed to the Customer;
  distribution: the Customer resells the Supplier's products, as a distributor, wholesaler, \
reseller or retailer;
  unknown if the passage does not say what flows; not_applicable for competitors.
- revenue_share: the percentage of the Supplier's revenue that comes from the Customer, as a \
number (59 for 59%), only if the passage states it: the most recent period's if several are \
stated, the bound if only a bound is stated ("more than 10%"); otherwise null.
- supplier_dependency, how much the Supplier relies on the Customer: largest_customer if the \
passage calls it the largest customer; significant_customer if it calls it significant, major or \
key, or states a revenue share; otherwise mentioned; not_applicable for competitors.
- customer_dependency, how much the Customer relies on the Supplier: sole_source if it is the \
sole or single source; limited_sources if it is one of a limited number or a few sources; \
one_of_several if it is one of several or many sources; otherwise mentioned; not_applicable for \
competitors.
- specificity, how hard what flows is to replace, judged only from words in the passage: \
specific if the passage calls it custom, customized, proprietary, sole-source or single-source, \
from a qualified supplier, subject to lengthy qualification, or designed for the Customer; \
generic if it calls it a commodity, standard, readily available, or available from multiple \
sources; otherwise unknown, which applies to most records; not_applicable for competitors.
- prominence: for competitors, principal if the passage calls it a principal, main, primary or \
key competitor, otherwise listed; not_applicable for Supply.

UNNAMED DEPENDENCIES
Extract an Unnamed dependency for each customer or supplier that a passage reports the filer \
relies on without naming it, as "Customer A accounted for 17% of revenue" or "one customer \
accounted for more than 10% of net sales"; "two customers accounted for 15% and 12%" gives two. \
A group such as "our ten largest customers", a counterparty the same passage names, and a \
general statement that the filer depends on suppliers are not Unnamed dependencies.
Fields: passage; role, customer or supplier; label, the words the passage uses for it \
("Customer A", "one customer"); quote, as for Link records; share, the stated percentage as a \
number, chosen as for revenue_share, or null; share_of, what the share is of: revenue, \
purchases, receivables, other or not_stated.

Return empty lists when the passages state no such relationship."""

LINK_TASK = Task(
    name="link_extraction",
    version="2",
    system=SYSTEM,
    output=LinkExtraction,
    max_tokens=MAX_OUTPUT_TOKENS,
)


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


def extract(
    run: Callable[[Sequence[WindowPassage]], LinkExtraction], window: Sequence[WindowPassage]
) -> list[LinkExtraction]:
    """A window's extraction, or each passage's on its own when the window's output is cut off.

    A long list in one passage can make a window's output outgrow the token budget; a single
    passage that still outgrows it fails loudly rather than losing its records.
    """
    try:
        return [run(window)]
    except TruncatedOutputError as error:
        if len(window) == 1:
            raise TruncatedOutputError(f"passage {window[0].number}: {error}") from error
    return [output for passage in window for output in extract(run, [passage])]


def normalize_text(text: str) -> str:
    """Text as quotes are compared: plain quote marks and dashes, single spaces."""
    text = unicodedata.normalize("NFKC", text).replace("\u00ad", "")
    text = re.sub(r"[\u2018\u2019\u201a\u201b\u2032]", "'", text)
    text = re.sub(r"[\u201c\u201d\u201e\u201f\u2033]", '"', text)
    text = re.sub(r"[\u2010-\u2015\u2212]", "-", text)
    return re.sub(r"\s+", " ", text).strip()


# An ellipsis joining quoted fragments, bare or in brackets; NFKC turns "\u2026" into "...".
_ELLIPSIS = re.compile(r"\s*[\[(]?\.{3,}[\])]?\s*")


def verified(quote: str, passage: str) -> bool:
    """Whether a quote's fragments appear verbatim in its passage, in the order quoted."""
    fragments = [fragment for fragment in _ELLIPSIS.split(normalize_text(quote)) if fragment]
    if not fragments or max(len(fragment) for fragment in fragments) < MIN_QUOTE_LENGTH:
        return False
    text = normalize_text(passage)
    position = 0
    for fragment in fragments:
        found = text.find(fragment, position)
        if found < 0:
            return False
        position = found + len(fragment)
    return True


def names_in(name: str, passage: str) -> bool:
    """Whether a counterparty's name appears in its passage, ignoring case."""
    name = normalize_text(name).casefold()
    return bool(name) and name in normalize_text(passage).casefold()
