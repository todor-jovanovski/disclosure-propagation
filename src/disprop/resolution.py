"""The entity-resolution task: which company a counterparty's name refers to (spec 5.4).

For each counterparty that a filing names, in an annual report's Link records or a disclosure's
Shock statements, the Resolver proposes the companies whose names or aliases, known when the filing
was accepted, match the name exactly, as an alias or by similar spelling. The Research model reads
the passages that use the name and each candidate's description as of the filing, and chooses one
candidate or none. A name without candidates is an External entity under its normalized name, and
needs no call.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task

# Reasoning about a handful of candidates is short; the answer is one number.
MAX_OUTPUT_TOKENS = 2_048
# Passages shown per name, so a name used throughout a report does not crowd out the candidates.
MAX_PASSAGES = 3
# Candidates offered per name, the best ranked: a short name such as "CF" can match dozens.
MAX_CANDIDATES = 20


class Resolution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The number of the chosen candidate, or null when none of them is the named organization.
    candidate: int | None


SYSTEM = """You identify which company a name in a filing with the SEC refers to.
You get the filer, the name as the filing writes it, the passages that use it, and numbered \
candidates: companies registered with the SEC whose names or aliases match the name, each \
described as of the filing. The filer may be shown as [Company] and its brands as [Brand 1] and \
so on. Answer with the number of the candidate that the passages refer to, or null if none of \
them is that organization.
- A candidate is the organization if the name is its name, a former name, a short form, the \
first word or an acronym of its name, its ticker, or a subsidiary or brand it owns; for a \
subsidiary that a candidate's annual report lists, answer with that candidate. A first word \
fits several companies ("Delta" begins Delta Air Lines and Delta Apparel), so let the passages \
decide which, if any.
- A similar spelling alone is not enough: "Delta Electronics" is not Delta Air Lines, and "Apple \
Hospitality" is not Apple.
- Judge from the passages: what the named organization does for or against the filer, its \
products and markets, and the places named, against each candidate's industry and size.
- Governments, agencies, universities, private companies and foreign companies without a US \
listing usually have no matching candidate: answer null for them, even when a candidate's name is \
similar.
- The filer and its own subsidiaries can be candidates; choose the filer when the name refers to \
itself or to one of its units."""

RESOLUTION_TASK = Task(
    name="entity_resolution",
    # Version 1 spoke of annual reports only; version 2 had no first words.
    version="3",
    system=SYSTEM,
    output=Resolution,
    max_tokens=MAX_OUTPUT_TOKENS,
)

# How the name relates to a candidate, by the kind of the alias it matched.
_MATCHED = {
    "name": "the name matches its name",
    "former_name": 'the name matches its former name "{alias}"',
    "short_name": 'the name is a short form of "{alias}"',
    "acronym": 'the name is an acronym of "{alias}"',
    "first_word": 'the name is the first word of "{alias}"',
    "subsidiary": 'the name matches "{alias}", a subsidiary its annual report listed',
    "ticker": "the name is its ticker",
}


@dataclass(frozen=True)
class CandidateCompany:
    """A candidate as the model sees it: facts known when the filing was accepted."""

    cik: int
    # The company's name at the filing.
    name: str
    # The alias that matched, its kind and how it matched (exact, alias or fuzzy).
    alias: str
    alias_kind: str
    match: str
    industry: str | None
    # Its primary symbol and market capitalization if it was a Listed firm in the Universe then.
    symbol: str | None
    market_cap: float | None


def money(value: float) -> str:
    """A market capitalization in two significant figures, as "$57 billion"."""
    for scale, unit in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if value >= scale:
            return f"${float(f'{value / scale:.2g}'):g} {unit}"
    return f"${float(f'{value:.2g}'):,.0f}"


def describe(candidate: CandidateCompany) -> str:
    if candidate.match == "fuzzy":
        matched = f'the name is only spelled like "{candidate.alias}"'
    else:
        matched = _MATCHED.get(candidate.alias_kind, 'the name matches "{alias}"')
        matched = matched.format(alias=candidate.alias)
    parts = [candidate.name, matched]
    if candidate.industry:
        parts.append(f"industry: {candidate.industry}")
    if candidate.symbol is None:
        parts.append("not a listed operating company then")
    elif candidate.market_cap is None:
        parts.append(f"listed as {candidate.symbol}")
    else:
        parts.append(f"listed as {candidate.symbol}, worth {money(candidate.market_cap)}")
    return "; ".join(parts)


def render(
    filer: str,
    report: str,
    counterparty: str,
    passages: Sequence[tuple[int, str]],
    candidates: Sequence[CandidateCompany],
) -> str:
    """The user message: the name, the passages that use it and the numbered candidates."""
    lines = [f"Filer: {filer}", f"Report: {report}", f"Name: {counterparty}", "", "Passages:"]
    lines.extend(f"[{number}] {text}" for number, text in passages[:MAX_PASSAGES])
    lines.extend(["", "Candidates:"])
    lines.extend(
        f"[{number}] {describe(candidate)}" for number, candidate in enumerate(candidates, 1)
    )
    return "\n".join(lines)


def ranked(candidates: Sequence[CandidateCompany]) -> list[CandidateCompany]:
    """The candidates offered for a name, at most `MAX_CANDIDATES`.

    Exact matches first, then aliases, then similar spellings; listed and larger first.
    """
    order = {"exact": 0, "alias": 1, "fuzzy": 2}
    ordered = sorted(
        candidates,
        key=lambda candidate: (
            order[candidate.match],
            candidate.symbol is None,
            -(candidate.market_cap or 0.0),
            candidate.cik,
        ),
    )
    return ordered[:MAX_CANDIDATES]


def chosen(
    resolution: Resolution, candidates: Sequence[CandidateCompany]
) -> CandidateCompany | None:
    """The candidate the model chose; a number outside the list counts as none."""
    number = resolution.candidate
    if number is None or not 1 <= number <= len(candidates):
        return None
    return candidates[number - 1]
