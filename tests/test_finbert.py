from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop.finbert import LABELS, sentences, tone
from disprop.steps import tone as step
from disprop.steps.disclosures import DISCLOSURES_SCHEMA
from tests.test_disclosures import context_with_documents


def test_sentences_split_at_full_stops_but_not_after_abbreviations_or_initials() -> None:
    found = sentences(
        [
            "Apple Inc. reported revenue of $97.3 billion, up 9%. Mr. J. Smith, the CFO, "
            "said demand stayed strong in the U.S. market. Will it last?",
            "(1)  Includes amortization.",
            "Results for the quarter ended Sept. 30 were in line.",
        ]
    )

    assert found == [
        "Apple Inc. reported revenue of $97.3 billion, up 9%.",
        "Mr. J. Smith, the CFO, said demand stayed strong in the U.S. market.",
        "Will it last?",
        "Results for the quarter ended Sept. 30 were in line.",
    ]


def test_tone_counts_each_sentences_most_likely_label() -> None:
    probabilities = np.array(
        [
            [0.1, 0.8, 0.1],
            [0.2, 0.1, 0.7],
            [0.6, 0.3, 0.1],
            [0.1, 0.85, 0.05],
        ]
    )

    found = tone(probabilities)

    assert LABELS == ("neutral", "positive", "negative")
    assert (found["sentences"], found["positive"], found["negative"], found["neutral"]) == (
        4,
        2,
        1,
        1,
    )
    assert found["net_tone"] == pytest.approx(0.25)
    assert found["positive_probability"] == pytest.approx(0.5125)
    assert tone(np.zeros((0, 3)))["net_tone"] is None


def test_the_step_rates_the_sentences_of_a_disclosures_narrative(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    accepted = datetime(2022, 4, 28, 20, 30, tzinfo=UTC)
    body = (
        b"<html><body><p>Item 2.02 Results of Operations and Financial Condition.</p>"
        b"<p>Revenue grew strongly in every region. Margins fell on higher costs.</p>"
        b"<table><tr><td>Revenue</td><td>97,278</td></tr></table></body></html>"
    )
    context = context_with_documents(tmp_path, accepted, ("body.htm", "8-K", body))
    row = {"cik": 1140859, "accession": "a", "form": "8-K", "accepted_at": accepted,
           "event_class": "earnings", "needs_classification": False, "items": ["2.02"]}  # fmt: skip
    context.tables.write(
        "disclosures", "development", pl.DataFrame([row], schema=DISCLOSURES_SCHEMA), "x"
    )
    read: list[str] = []

    def classify(texts: Sequence[str]) -> np.ndarray:
        read.extend(texts)
        rated = {"Item": [0.8, 0.1, 0.1], "Revenue": [0.1, 0.8, 0.1], "Margins": [0.1, 0.1, 0.8]}
        return np.array([rated[text.split()[0]] for text in texts])

    monkeypatch.setattr(step, "load_classifier", lambda: classify)

    found = step.FINBERT_TONE.compute(context, "a").row(0, named=True)

    # The table is no narrative.
    assert not any("97,278" in text for text in read)
    assert "Revenue grew strongly in every region." in read
    # The item's heading is the narrative's first sentence, as the Shock statement task reads it.
    assert (found["sentences"], found["positive"], found["negative"]) == (3, 1, 1)
    assert found["net_tone"] == pytest.approx(0.0) and found["accepted_at"] == accepted
