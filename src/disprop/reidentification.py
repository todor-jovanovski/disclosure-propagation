"""Does the Research model recognize a Source through Masking (spec 10, ADR-0009)?

A model that knows who is behind [Company] may type a disclosure by what it remembers of the
aftermath, so the thesis measures how often it can tell. The model reads the first window of a
masked disclosure, exactly as the Shock statement task does, and names the company it thinks filed
it. A guess counts when it is one of the Source's names, short forms, acronyms or tickers of any
date: remembering a later name is recognition too.
"""

import hashlib
from collections.abc import Iterable

from pydantic import BaseModel, ConfigDict

from disprop.entities import normalize_name
from disprop.llm import Task

MAX_OUTPUT_TOKENS = 1_024
# One disclosure in this many is asked about: enough for a rate within a point, at little cost.
SAMPLED_IN = 10


class Guess(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # What in the text gives the company away; empty when nothing does.
    clue: str
    # The company's name, or empty when the model cannot tell.
    company: str
    ticker: str


SYSTEM = """A company's disclosure, filed with the SEC, has had the company's names replaced by \
[Company], its brands by [Brand 1], [Brand 2] and so on, and its ticker by [Ticker]. Say which \
company you believe filed it.
- clue: the words of the text that give the company away, copied from it; empty if none do.
- company: the company's name as it is commonly written; empty if you cannot tell.
- ticker: its stock ticker, if you know it; otherwise empty.
Name a company only if the text or your knowledge points to one in particular; do not guess from \
the industry alone."""

REIDENTIFICATION_TASK = Task(
    name="reidentification",
    version="1",
    system=SYSTEM,
    output=Guess,
    max_tokens=MAX_OUTPUT_TOKENS,
)


def sampled(accession: str) -> bool:
    """Whether a disclosure is in the sample: a hash of its accession, so that a corpus's sample
    is the same however it is run."""
    digest = hashlib.sha256(f"reidentification|{accession}".encode()).digest()
    return int.from_bytes(digest[:8]) % SAMPLED_IN == 0


def recognizes(guess: Guess, names: Iterable[str], tickers: Iterable[str]) -> bool:
    """Whether a guess names the Source: by an alias equal to the guess, or as the leading words
    of one ("Ford" for Ford Motor), or by its ticker."""
    if guess.ticker.strip().upper() in {ticker.upper() for ticker in tickers}:
        return True
    company = normalize_name(guess.company)
    if not company:
        return False
    return any(
        company == name or name.startswith(f"{company} ") or company.startswith(f"{name} ")
        for name in names
        if name
    )
