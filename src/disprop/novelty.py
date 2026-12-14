"""The Novelty task: an Event's statements judged against the Source's earlier ones (spec 6.2-6.3).

Novelty compares typed statements rather than whole disclosures, so a full release can be judged
against both the preliminary release before it and the previous quarter's guidance. The earlier
statements are the Source's verified statements of the same Channel from its Events since and
including its previous scheduled release, within a year and a month; a Channel without earlier
statements is new without a call. A statement judged changed or reiterated must name the earlier
statement it matches, and a judgment that names none of the earlier statements, or none at all,
leaves the statement new, since nothing shows that an earlier one was on its subject.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task

# The longest span of earlier Events, when the previous scheduled release is older or missing.
MAX_SPAN_DAYS = 400
# A quote is shortened to this length for the comparison.
MAX_QUOTE_CHARACTERS = 400
MAX_OUTPUT_TOKENS = 4_096


Novelty = Literal["new", "changed", "reiterated"]


class Judgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The new statement's number, then the earlier statement it matches, if any.
    statement: int
    earlier: int | None
    novelty: Novelty


class Judgments(BaseModel):
    model_config = ConfigDict(extra="forbid")

    judgments: list[Judgment]


SYSTEM = """You compare a company's new statements with its earlier ones. The company's names are \
replaced by [Company], its brands by [Brand 1], [Brand 2] and so on. All statements are on the \
same channel, named at the top.
For each new statement, look for earlier statements on the same subject: the same thing the \
statement is about, such as the demand for the same product, the same input's cost, or the same \
guidance item for the same period. Then judge it:
- new: no earlier statement is on the same subject;
- changed: the latest earlier statement on the same subject differs in direction, magnitude or \
value, as a raised or lowered figure, a reversal or a different range;
- reiterated: it says the same as the latest earlier statement on the same subject.
In earlier, give the number of that latest earlier statement on the same subject, or null when \
the statement is new. Give one judgment for each new statement."""

NOVELTY_TASK = Task(
    name="novelty",
    version="1",
    system=SYSTEM,
    output=Judgments,
    max_tokens=MAX_OUTPUT_TOKENS,
)


@dataclass(frozen=True)
class Statement:
    """A verified statement as the comparison shows it."""

    accession: str
    number: int
    accepted: date
    channel: str
    subject: str
    quantity_direction: str
    stated_change: str
    quote: str


def _line(label: str, statement: Statement, *, dated: bool) -> str:
    quote = statement.quote[:MAX_QUOTE_CHARACTERS]
    stated = f'; stated "{statement.stated_change}"' if statement.stated_change else ""
    when = f"{statement.accepted.isoformat()}, " if dated else ""
    return (
        f'[{label}] {when}subject "{statement.subject}"; direction '
        f'{statement.quantity_direction}{stated}: "{quote}"'
    )


def render(channel: str, earlier: Sequence[Statement], current: Sequence[Statement]) -> str:
    """The message: earlier statements oldest first, numbered E1..., and new ones N1...."""
    lines = [f"Channel: {channel}", "", "Earlier statements, oldest first:"]
    lines.extend(
        _line(f"E{number}", statement, dated=True)
        for number, statement in enumerate(earlier, start=1)
    )
    lines.extend(["", "New statements:"])
    lines.extend(
        _line(f"N{number}", statement, dated=False)
        for number, statement in enumerate(current, start=1)
    )
    return "\n".join(lines)


@dataclass(frozen=True)
class Judged:
    statement: Statement
    # The model's judgment, if it gave one for this statement.
    model_novelty: str | None
    matched: Statement | None
    # The Novelty that counts: changed or reiterated only with a valid earlier statement.
    novelty: str


def judged(
    earlier: Sequence[Statement], current: Sequence[Statement], judgments: Sequence[Judgment]
) -> list[Judged]:
    """Each new statement's Novelty, with the earlier statement a judgment names."""
    by_number = {judgment.statement: judgment for judgment in judgments}
    results: list[Judged] = []
    for number, statement in enumerate(current, start=1):
        judgment = by_number.get(number)
        if judgment is None:
            results.append(Judged(statement, None, None, "new"))
            continue
        index = judgment.earlier
        matched = earlier[index - 1] if index is not None and 1 <= index <= len(earlier) else None
        novelty = judgment.novelty if judgment.novelty == "new" or matched else "new"
        results.append(Judged(statement, judgment.novelty, matched, novelty))
    return results
