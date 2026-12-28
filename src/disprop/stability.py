"""How far the Shock statements depend on the prompt's wording (spec 9.1).

The Research model reads the same windows three times: as the step does, once more in the same
words, and with a preface that changes nothing the instructions ask for. The second reading shows
how far the server alone changes an answer, by rounding (ADR-0017); what the third changes beyond
it comes from the wording, and a field that flips under it is ambiguous: with the author's blind
labels it decides which fields are coarsened before the full corpus runs.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

from pydantic import BaseModel

from disprop.entities import normalize_name
from disprop.llm import LlmClient, Task, TruncatedOutputError
from disprop.statements import (
    STATEMENT_TASK,
    ShockStatement,
    ShockStatements,
    split_statements,
)

PREFACE = (
    "Below are your instructions, then a text to apply them to. Read both to the end before you "
    "answer, and follow the instructions exactly.\n\n"
)
FIELDS = (
    "channel",
    "quantity_direction",
    "tone",
    "scope",
    "timing",
    "magnitude",
    "control_subtype",
)
# Two quotes state the same claim when they share this much of the shorter one's words.
SHARED_WORDS = 0.6


def repeated[T: BaseModel](task: Task[T]) -> Task[T]:
    """The same task as a version of its own, so that its calls are asked a second time."""
    return replace(task, version=f"{task.version}-repeated")


def perturbed[T: BaseModel](task: Task[T]) -> Task[T]:
    """The task with the same instructions behind a preface, as a version of its own."""
    return replace(task, version=f"{task.version}-perturbed", system=PREFACE + task.system)


def readings(
    client: LlmClient,
    window: Sequence[tuple[str, str]],
    message: Callable[[Sequence[tuple[str, str]]], str],
) -> list[list[ShockStatement]] | None:
    """A window's statements as recorded, read again and reworded, or None if one of its
    paragraphs is cut off on its own; a window cut off is read in halves, as the step reads it."""

    def read(task: Task[ShockStatements]) -> list[ShockStatement]:
        parts = split_statements(lambda part: client.run(task, message(part)), window)
        return [statement for _, output in parts for statement in output.statements]

    tasks = (STATEMENT_TASK, repeated(STATEMENT_TASK), perturbed(STATEMENT_TASK))
    try:
        return [read(task) for task in tasks]
    except TruncatedOutputError:
        return None


@dataclass
class Agreement:
    """What two readings of the same windows agree on."""

    first: int = 0
    second: int = 0
    matched: int = 0
    same: dict[str, int] | None = None

    def add(self, first: Sequence[ShockStatement], second: Sequence[ShockStatement]) -> None:
        self.first += len(first)
        self.second += len(second)
        same = self.same = self.same or dict.fromkeys(FIELDS, 0)
        for one, other in match(first, second):
            self.matched += 1
            for field in FIELDS:
                same[field] += getattr(one, field) == getattr(other, field)

    @property
    def overlap(self) -> float:
        """Matched statements as a share of both readings', as F1 is."""
        total = self.first + self.second
        return 2 * self.matched / total if total else 1.0

    def fields(self) -> dict[str, float]:
        """The share of matched statements that keep each field."""
        return (
            {name: count / self.matched for name, count in (self.same or {}).items()}
            if (self.matched)
            else {}
        )


def match(
    first: Sequence[ShockStatement], second: Sequence[ShockStatement]
) -> list[tuple[ShockStatement, ShockStatement]]:
    """The statements of two readings that state the same claim: the closest quotes first, each
    used once, a sentence with two claims paired by Channel."""
    words = [
        [set(normalize_name(statement.quote).split()) for statement in reading]
        for reading in (first, second)
    ]
    candidates = []
    for one, own in enumerate(words[0]):
        for other, theirs in enumerate(words[1]):
            shared = len(own & theirs) / max(min(len(own), len(theirs)), 1)
            if shared >= SHARED_WORDS:
                alike = first[one].channel == second[other].channel
                candidates.append((-shared, not alike, one, other))
    pairs, used = [], (set(), set())
    for _, _, one, other in sorted(candidates):
        if one not in used[0] and other not in used[1]:
            used[0].add(one)
            used[1].add(other)
            pairs.append((first[one], second[other]))
    return pairs
