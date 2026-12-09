from collections.abc import Sequence

import pytest

from disprop.extraction import (
    LINK_TASK,
    LinkExtraction,
    WindowPassage,
    extract,
    names_in,
    render,
    verified,
    windows,
)
from disprop.llm import TruncatedOutputError


def passage(number: int, size: int = 100) -> WindowPassage:
    return WindowPassage(number, "1", "Customers", "x" * size)


def test_windows_group_consecutive_passages_within_the_limits() -> None:
    grouped = windows([passage(1, 4_000), passage(2, 1_500), passage(3, 1_000), passage(4)])

    assert [[p.number for p in window] for window in grouped] == [[1, 2], [3, 4]]
    assert len(windows([passage(number) for number in range(20)])) == 3


def test_the_message_numbers_each_passage_with_its_place() -> None:
    message = render(
        "Skyworks Solutions, Inc.",
        "10-K accepted 2021-11-18",
        [WindowPassage(7, "1", "Customers", "Apple accounted for 59% of our net revenue.")],
    )

    assert message == (
        "Filer: Skyworks Solutions, Inc.\nReport: 10-K accepted 2021-11-18\n\n"
        "[7] (Section 1, under the heading 'Customers')\n"
        "Apple accounted for 59% of our net revenue."
    )


def test_quotes_and_names_must_appear_in_their_passage() -> None:
    text = (
        "Sales to Apple Inc. (\u201cApple\u201d) accounted for 59%\nof net revenue \u2014 a record."
    )

    assert verified('Sales to Apple Inc. ("Apple") accounted for 59% of net revenue - a', text)
    assert not verified("Sales to Apple accounted for 59% of net revenue", text)
    assert not verified("Apple Inc.", text)
    assert names_in("APPLE INC.", text)
    assert not names_in("Samsung", text)


def test_quoted_fragments_joined_by_an_ellipsis_must_appear_in_order() -> None:
    text = "Our key customers include Amazon, Apple Inc. (“Apple”), Arris, Bose and Cisco."

    assert verified("Our key customers include ... Bose", text)
    assert verified("Our key customers include…Arris, Bose", text)
    assert verified("Our key customers include [...] Cisco.", text)
    assert not verified("Our key customers include ... Samsung", text)
    assert not verified("Bose ... Our key customers include", text)
    assert not verified("Amazon ... Bose", text)


def test_a_window_cut_off_at_the_budget_is_extracted_passage_by_passage() -> None:
    calls: list[list[int]] = []

    def run(window: Sequence[WindowPassage]) -> LinkExtraction:
        calls.append([p.number for p in window])
        if len(window) > 1 or window[0].number == 9:
            raise TruncatedOutputError("link_extraction reached 8192 tokens")
        return LinkExtraction(links=[], unnamed_dependencies=[])

    assert len(extract(run, [passage(1), passage(2)])) == 2
    assert calls == [[1, 2], [1], [2]]
    with pytest.raises(TruncatedOutputError, match="passage 9"):
        extract(run, [passage(8), passage(9)])


def test_the_output_schema_is_strict_for_structured_decoding() -> None:
    schema = LINK_TASK.output.model_json_schema()
    link = schema["$defs"]["LinkRecord"]

    assert link["additionalProperties"] is False
    assert set(link["required"]) == set(link["properties"])
    assert link["properties"]["role"]["enum"] == ["customer", "supplier", "competitor"]
    # The quote comes before the attributes read from it.
    assert list(link["properties"])[:4] == ["passage", "counterparty", "role", "quote"]
