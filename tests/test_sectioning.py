from disprop.documents import Block
from disprop.sectioning import WHOLE, split_items, whole

PARAGRAPH = "The Company designs, manufactures and markets products. " * 50


def report(*parts: str | list[str]) -> list[Block]:
    blocks = []
    for part in parts:
        blocks.extend(Block(text) for text in ([part] if isinstance(part, str) else part))
    return blocks


CONTENTS = [
    "Item 1. | Business | 1",
    "Item 1A. | Risk Factors | 5",
    "Item 2. | Properties | 15",
    "Item 7. | Management's Discussion and Analysis | 20",
    "Item 8. | Financial Statements and Supplementary Data | 30",
    "Item 15. | Exhibits | 64",
]


def test_items_are_found_after_the_table_of_contents_in_item_order() -> None:
    blocks = report(
        "FORM 10-K",
        CONTENTS,
        "PART I",
        "Item 1. Business",
        [PARAGRAPH] * 2,
        "Item 1A.",
        "Risk Factors",
        PARAGRAPH,
        "Items 2 and 3. Properties and Legal Proceedings",
        "None.",
        "Item 7. Management's Discussion and Analysis",
        PARAGRAPH,
        # A running header repeating an earlier item is not a new section.
        "Item 1A. Risk Factors (continued)",
        PARAGRAPH,
        "Item 8. Financial Statements and Supplementary Data",
        [PARAGRAPH] * 3,
        "Item 15. Exhibits",
        "Exhibit 21.1 Subsidiaries",
    )

    sections = split_items(blocks, "10-K")

    assert sections is not None
    assert [(section.item, section.title) for section in sections] == [
        ("1", "Business"),
        ("1A", "Risk Factors"),
        ("7", "Management's Discussion and Analysis"),
        ("8", "Financial Statements and Supplementary Data"),
    ]
    item7 = sections[2]
    assert [block.text for block in blocks[item7.start : item7.end]][-2:] == [
        "Item 1A. Risk Factors (continued)",
        PARAGRAPH,
    ]


def test_financial_statements_at_the_end_are_kept_from_the_exhibits_item_on() -> None:
    blocks = report(
        CONTENTS,
        "Item 1. Business",
        PARAGRAPH,
        "Item 7. Management's Discussion and Analysis",
        PARAGRAPH,
        "Item 8. Financial Statements",
        "See the Index to Consolidated Financial Statements on page F-1.",
        "Item 15. Exhibits",
        "SIGNATURES",
        "Notes to Consolidated Financial Statements",
        PARAGRAPH,
    )

    sections = split_items(blocks, "10-K")

    assert sections is not None
    assert [section.item for section in sections] == ["1", "7", "8", "15"]
    assert sections[-1].end == len(blocks)


def test_reports_without_a_table_of_contents_ignore_later_cross_references() -> None:
    blocks = report(
        "\u2610 Item 17 \u2612 Item 18",
        "ITEM 1. BUSINESS.",
        PARAGRAPH,
        "ITEM 1.A. RISK FACTORS.",
        PARAGRAPH,
        "ITEM 7. MANAGEMENT'S DISCUSSION AND ANALYSIS.",
        PARAGRAPH,
        "ITEM 8. FINANCIAL STATEMENTS.",
        "The financial statements are listed under Item 15.",
        "ITEM 9. CHANGES IN AND DISAGREEMENTS WITH ACCOUNTANTS.",
        "ITEM 10. DIRECTORS.",
        "ITEM 11. EXECUTIVE COMPENSATION.",
        "SIGNATURES",
        "ITEM 8 (a)(2) OF FORM 10-K",
        [PARAGRAPH] * 2,
    )

    sections = split_items(blocks, "10-K")

    assert sections is not None
    # Without an exhibits item, the pages at the end start at the last item heading.
    assert [section.item for section in sections] == ["1", "1A", "7", "8", "11"]
    assert sections[-1].end == len(blocks)


def test_a_20f_keeps_the_sub_items_of_its_kept_items() -> None:
    contents = ["Item 3. Key Information 3", "Item 4. Information on the Company 13"]
    blocks = report(
        contents,
        "Item 5. Operating and Financial Review 23",
        "Item 3. Key Information",
        PARAGRAPH,
        "Item 3.D Risk Factors",
        PARAGRAPH,
        "Item 4. Information on the Company",
        PARAGRAPH,
        "Item 4A. Unresolved Staff Comments",
        "Item 5. Operating and Financial Review",
        [PARAGRAPH] * 2,
        "Item 18. Financial Statements",
        [PARAGRAPH] * 2,
    )

    sections = split_items(blocks, "20-F")

    assert sections is not None
    assert [section.item for section in sections] == ["3", "3D", "4", "4A", "5", "18"]


def test_reports_without_their_expected_items_are_not_split() -> None:
    # A cross-reference index at the end lists the items but no body follows them.
    blocks = report([PARAGRAPH] * 5, CONTENTS)

    assert split_items(blocks, "10-K") is None
    assert split_items(report(PARAGRAPH), "40-F") is None
    assert [(section.item, section.start, section.end) for section in whole(blocks)] == [
        (WHOLE, 0, len(blocks))
    ]
