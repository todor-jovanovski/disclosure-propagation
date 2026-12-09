"""The Event classification tasks: 6-K earnings releases and CEO or CFO changes (spec 6.6).

A keyword screen keeps the disclosures that could be either (`disclosure_screens`), and the
Research model decides, quoting the sentence it decides from. The quote must appear in the
disclosure, as Link quotes must, so a decision the model cannot ground is not taken.
"""

import re
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

from disprop.llm import Task

# The start of each document carries what decides: a release's headline, an 8-K's items.
MAX_DOCUMENT_CHARACTERS = 6_000
MAX_CHARACTERS = 20_000
MAX_OUTPUT_TOKENS = 2_048
# An 8-K's first item heading, after the cover page's boilerplate.
_FIRST_ITEM = re.compile(r"^Item\s*\d+\.\d{2}\b", re.MULTILINE | re.IGNORECASE)


class EarningsRelease(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The sentence that reports the results, copied from the filing; empty when there is none.
    quote: str
    earnings_release: bool


class OfficerChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # The sentence that reports the departure or appointment; empty when there is none.
    quote: str
    officer_change: bool


EARNINGS_RELEASE_SYSTEM = """You classify reports that foreign companies file with the SEC on \
Form 6-K.
Decide whether the filing reports the filer's own financial results for a completed fiscal \
period: a quarter, a half-year or a full year, as in an earnings release, an interim report or \
annual results with figures such as revenue, profit or earnings per share.
These are not earnings releases: monthly or weekly sales or delivery figures, notices of a coming \
results date or call, transcripts and presentations of results released before, resolutions of a \
board or a shareholders' meeting that approve financial statements, dividend or meeting notices, \
and other companies' results.
Copy into quote, character for character, the sentence of the filing that reports the results \
(as "TSMC Reports Third Quarter EPS of NT$5.30"), or leave it empty when the filing is not an \
earnings release."""

OFFICER_CHANGE_SYSTEM = """You classify current reports that US companies file with the SEC on \
Form 8-K under Item 5.02.
Decide whether the filing reports that the filer's chief executive officer or chief financial \
officer is leaving the office or that someone is appointed to it, including interim appointments, \
retirements, resignations, terminations and deaths, and departures announced to take effect later.
These are not such changes: changes of other officers or of directors only, a chief executive or \
chief financial officer who keeps the office while taking or leaving another title such as \
chairman, and compensation or contract changes without a departure or appointment.
Copy into quote, character for character, the sentence of the filing that reports the change \
(as "On March 3, 2022, John Smith resigned as Chief Financial Officer"), or leave it empty when \
the filing reports no such change."""

EARNINGS_RELEASE_TASK = Task(
    name="earnings_release",
    version="1",
    system=EARNINGS_RELEASE_SYSTEM,
    output=EarningsRelease,
    max_tokens=MAX_OUTPUT_TOKENS,
)

OFFICER_CHANGE_TASK = Task(
    name="officer_change",
    version="1",
    system=OFFICER_CHANGE_SYSTEM,
    output=OfficerChange,
    max_tokens=MAX_OUTPUT_TOKENS,
)


def excerpt(documents: Sequence[tuple[str, str]]) -> str:
    """The start of each document, in filing order, within the overall limit.

    `documents` holds each document's description and text; an 8-K starts at its first item.
    """
    parts: list[str] = []
    size = 0
    for description, text in documents:
        item = _FIRST_ITEM.search(text)
        body = text[item.start() :] if item else text
        part = f"[{description}]\n{body[:MAX_DOCUMENT_CHARACTERS]}"
        if size + len(part) > MAX_CHARACTERS:
            part = part[: MAX_CHARACTERS - size]
        if not part:
            break
        parts.append(part)
        size += len(part)
    return "\n\n".join(parts)


def render(filer: str, form: str, accepted: str, text: str) -> str:
    return f"Filer: {filer}\nForm: {form}, accepted {accepted}\n\n{text}"
