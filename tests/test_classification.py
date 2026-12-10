import pytest

from disprop.classification import (
    EARNINGS_EVENT_TASK,
    MAX_CHARACTERS,
    MAX_DOCUMENT_CHARACTERS,
    OFFICER_CHANGE_TASK,
    excerpt,
    render,
)
from disprop.steps.classification import classified

RELEASE = "TSMC Reports Third Quarter EPS of NT$5.30. Revenue rose 22.6% year over year."


def test_the_excerpt_keeps_the_start_of_each_document_within_the_limit() -> None:
    documents = [
        ("Form 6-K", "Cover page. " * 10),
        ("Exhibit 99.1", RELEASE + " Details." * 2_000),
        ("Exhibit 99.2", "Presentation." * 5_000),
        ("Exhibit 99.3", "More." * 5_000),
        ("Exhibit 99.4", "Cut short." * 5_000),
        ("Exhibit 99.5", "Never reached." * 5_000),
    ]
    text = excerpt(documents)
    assert text.startswith("[Form 6-K]\nCover page.")
    assert "[Exhibit 99.1]\n" + RELEASE in text
    assert len(text) <= MAX_CHARACTERS + 2 * len(documents)
    release = text.split("[Exhibit 99.1]\n")[1].split("\n\n[Exhibit 99.2]")[0]
    assert len(release) == MAX_DOCUMENT_CHARACTERS
    assert "[Exhibit 99.4]\nCut short." in text
    assert "Never reached" not in text


@pytest.mark.parametrize(
    ("decision", "quote", "expected"),
    [
        (True, "TSMC Reports Third Quarter EPS of NT$5.30", (True, True)),
        # A decision the model cannot ground in what it read is not taken.
        (True, "TSMC reports record fourth quarter results", (False, False)),
        (False, "TSMC Reports Third Quarter EPS of NT$5.30", (True, False)),
        (False, "", (False, False)),
    ],
)
def test_a_positive_decision_counts_only_with_a_verified_quote(
    decision: bool, quote: str, expected: tuple[bool, bool]
) -> None:
    assert classified(decision, quote, RELEASE) == expected


def test_an_8k_starts_at_its_first_item() -> None:
    item = "Item 5.02. Departure of Certain Officers\nOn March 3"
    body = f"FORM 8-K\nCheck the appropriate box below\n{item}"
    assert excerpt([("8-K", body)]) == f"[8-K]\n{item}"


def test_the_message_names_the_filer_and_form() -> None:
    message = render("Taiwan Semiconductor Manufacturing Co Ltd", "6-K", "2021-10-14", RELEASE)
    assert message.startswith(
        "Filer: Taiwan Semiconductor Manufacturing Co Ltd\nForm: 6-K, accepted"
    )


def test_the_output_schemas_are_strict_and_quote_before_deciding() -> None:
    for task, field in (
        (EARNINGS_EVENT_TASK, "releases_results_or_guidance"),
        (OFFICER_CHANGE_TASK, "officer_change"),
    ):
        schema = task.output.model_json_schema()
        assert schema["additionalProperties"] is False
        assert schema["required"] == ["quote", field]
