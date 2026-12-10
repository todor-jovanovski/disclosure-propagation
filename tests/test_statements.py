import pytest

from disprop.documents import Block
from disprop.llm import TruncatedOutputError
from disprop.statements import (
    MAX_WINDOW_CHARACTERS,
    STATEMENT_TASK,
    ShockStatements,
    narrative,
    render,
    split_statements,
    window_text,
    windows,
)

EIGHT_K = [
    Block("FORM 8-K"),
    Block("Item 2.02 Results of Operations and Financial Condition"),
    Block("The information in Item 2.02 shall not be deemed filed for purposes of Section 18."),
]
RELEASE = [
    Block("Revenue | 1,300 | 1,000", table=True),
    Block("Revenue of $1.3 billion, up 30% on higher 737 deliveries."),
    Block("This release contains forward-looking statements within the meaning of the Act."),
    Block("We expect part shortages to persist through 2023."),
]


def test_the_narrative_leaves_out_tables_cover_pages_and_boilerplate() -> None:
    assert narrative([("8-K", EIGHT_K), ("EX-99.1", RELEASE)]) == [
        ("8-K", "Item 2.02 Results of Operations and Financial Condition"),
        ("EX-99.1", "Revenue of $1.3 billion, up 30% on higher 737 deliveries."),
        ("EX-99.1", "We expect part shortages to persist through 2023."),
    ]


def test_windows_group_consecutive_paragraphs_and_name_their_documents() -> None:
    paragraphs = [("EX-99.1", "p" * 5_000)] * 3 + [("EX-99.2", "q" * (MAX_WINDOW_CHARACTERS + 1))]
    grouped = windows(paragraphs)
    assert [len(window) for window in grouped] == [2, 1, 1]
    assert window_text([("8-K", "a"), ("EX-99.1", "b"), ("EX-99.1", "c")]) == (
        "[8-K]\na\n[EX-99.1]\nb\nc"
    )


def test_the_message_names_the_form_and_its_items() -> None:
    assert render("8-K", ["2.02", "9.01"], "2022-11-03", "text") == (
        "Filer: [Company]\nForm: 8-K; items 2.02, 9.01, accepted 2022-11-03\n\ntext"
    )
    assert render("6-K", [], "2022-10-13", "text").startswith(
        "Filer: [Company]\nForm: 6-K, accepted"
    )


def test_a_window_cut_off_at_the_budget_is_split_in_halves() -> None:
    window = [("EX-99.1", "a"), ("EX-99.1", "b"), ("EX-99.1", "c")]
    calls: list[int] = []

    def run(part: object) -> ShockStatements:
        calls.append(len(part))  # type: ignore[arg-type]
        if len(part) > 1:  # type: ignore[arg-type]
            raise TruncatedOutputError("too long")
        return ShockStatements(statements=[])

    results = split_statements(run, window)
    assert [len(part) for part, _ in results] == [1, 1, 1]
    assert calls == [3, 1, 2, 1, 1]
    with pytest.raises(TruncatedOutputError, match="one paragraph"):
        split_statements(lambda _: (_ for _ in ()).throw(TruncatedOutputError("x")), window[:1])


def test_the_output_schema_is_strict_and_quotes_first() -> None:
    schema = STATEMENT_TASK.output.model_json_schema()
    statement = schema["$defs"]["ShockStatement"]
    assert statement["additionalProperties"] is False
    assert statement["required"][0] == "quote"
    assert "novelty" not in statement["properties"]
