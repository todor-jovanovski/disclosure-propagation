"""The FinBERT sentiment baseline (spec 11.3, ADR-0011): the tone of each Event disclosure.

FinBERT (Huang, Wang and Yang 2023) is BERT pretrained on 10-Ks, 10-Qs, earnings call transcripts
and analyst reports, then fine-tuned on 10,000 analyst-report sentences labeled positive, negative
or neutral; its weights were last changed in October 2022, within the cutoff rule. It classifies
each sentence of a disclosure's narrative, the paragraphs the Shock statement task reads, unmasked,
since a sentence classifier can neither recognize a company nor recall what followed. A
disclosure's net tone is its share of positive sentences less its share of negative ones; the
Predictive track receives the counts and shares, from which it learns its own weights, as it does
the taxonomy's components.

Sentences are split by rule at a full stop, question or exclamation mark followed by a capital,
except after abbreviations ("Inc.", "U.S.") and initials, and a fragment of fewer than three words,
such as a table's leftover label, is no sentence. The model runs where the `finbert` extra is
installed (`uv sync --extra finbert`), on a GPU when there is one, and its probabilities are
rounded to four decimals: on 2,647 sentences a CPU and Apple's GPU gave every sentence the same
label and probabilities equal to the fourth decimal.
"""

import importlib
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Any

import numpy as np

MODEL = "yiyanghkust/finbert-tone"
REVISION = "4921590d3c0c3832c0efea24c8381ce0bda7844b"
# The model's output order.
LABELS = ("neutral", "positive", "negative")
MAX_TOKENS = 512
BATCH_SIZE = 32
MIN_WORDS = 3

_BOUNDARY = re.compile(r"(?<=[.!?])[\"'\u201d\u2019)\]]*\s+(?=[\"'\u201c\u2018(\[]?[A-Z0-9])")
_LAST_WORD = re.compile(r"([A-Za-z][A-Za-z.]*)\.$")
_WORD = re.compile(r"[A-Za-z]{2,}")
_ABBREVIATIONS = frozenset(
    {
        "inc", "corp", "co", "ltd", "llc", "plc", "no", "nos", "mr", "mrs", "ms", "dr", "st",
        "jr", "sr", "vs", "etc", "approx", "e.g", "i.e", "u.s", "u.k", "jan", "feb", "mar", "apr",
        "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec", "fig", "sq", "ft", "dept",
        "est", "avg", "corps", "bros",
    }
)  # fmt: skip

# Probabilities of each sentence in `LABELS` order.
Classifier = Callable[[Sequence[str]], np.ndarray]


def _ends_sentence(piece: str) -> bool:
    """Whether a piece ending in a full stop ends a sentence: not after an abbreviation or an
    initial."""
    last = _LAST_WORD.search(piece)
    if last is None:
        return True
    word = last.group(1).lower()
    return len(word) > 1 and word not in _ABBREVIATIONS


def sentences(paragraphs: Iterable[str]) -> list[str]:
    """The sentences of some paragraphs, each of at least three words."""
    found: list[str] = []
    for paragraph in paragraphs:
        text = " ".join(paragraph.split())
        start, pending = 0, ""
        for match in _BOUNDARY.finditer(text):
            piece = pending + text[start : match.start()]
            start = match.end()
            if _ends_sentence(piece):
                found.append(piece)
                pending = ""
            else:
                pending = piece + " "
        found.append(pending + text[start:])
    return [sentence for sentence in found if len(_WORD.findall(sentence)) >= MIN_WORDS]


def tone(probabilities: np.ndarray) -> dict[str, float | int | None]:
    """A disclosure's tone from its sentences' probabilities: counts by label, the net tone and
    the mean probability of each label."""
    rounded = np.round(probabilities, 4)
    labels = rounded.argmax(axis=1) if len(rounded) else np.array([], dtype=int)
    counts = {label: int((labels == index).sum()) for index, label in enumerate(LABELS)}
    total = len(labels)
    means = rounded.mean(axis=0) if total else np.full(len(LABELS), np.nan)
    return {
        "sentences": total,
        **counts,
        "net_tone": (counts["positive"] - counts["negative"]) / total if total else None,
        "positive_probability": float(means[1]) if total else None,
        "negative_probability": float(means[2]) if total else None,
    }


def load_classifier() -> Classifier:
    """FinBERT at its pinned revision, which needs the `finbert` extra."""
    torch: Any = importlib.import_module("torch")
    transformers: Any = importlib.import_module("transformers")
    if torch.cuda.is_available():
        device = "cuda"
    elif torch.backends.mps.is_available():
        device = "mps"
    else:
        device = "cpu"
    # The checkpoint has only a WordPiece vocabulary, which the BERT tokenizer reads as it is.
    tokenizer = transformers.BertTokenizer.from_pretrained(MODEL, revision=REVISION)
    model = transformers.BertForSequenceClassification.from_pretrained(MODEL, revision=REVISION)
    model.to(device).eval()

    def classify(texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.zeros((0, len(LABELS)))
        # Sentences of similar length share a batch, so little of it is padding.
        order = sorted(range(len(texts)), key=lambda index: len(texts[index]))
        result = np.zeros((len(texts), len(LABELS)))
        with torch.inference_mode():
            for begin in range(0, len(order), BATCH_SIZE):
                chosen = order[begin : begin + BATCH_SIZE]
                inputs = tokenizer(
                    [texts[index] for index in chosen],
                    padding=True,
                    truncation=True,
                    max_length=MAX_TOKENS,
                    return_tensors="pt",
                ).to(device)
                logits = model(**inputs).logits.float()
                result[chosen] = torch.softmax(logits, dim=-1).cpu().numpy()
        return result

    return classify


def runtime() -> dict[str, str]:
    """The model and the library versions that compute it, which change its outputs."""
    versions = {
        name: importlib.import_module(name).__version__ for name in ("torch", "transformers")
    }
    return {"model": MODEL, "revision": REVISION, **versions}
