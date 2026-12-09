from disprop.passages import (
    BlockRow,
    KnownNames,
    NameFinder,
    build_passages,
    common_terms,
    signals,
    vocabulary,
)


def rows(*texts: str | tuple[str, bool], section: str = "1") -> list[BlockRow]:
    built = []
    for index, item in enumerate(texts):
        text, table = item if isinstance(item, tuple) else (item, False)
        built.append(BlockRow(index, section, text, table, bold=False))
    return built


def test_passages_carry_headings_join_lists_tables_and_broken_paragraphs() -> None:
    passages = build_passages(
        rows(
            "Customers",
            "Our largest customers include the following companies:",
            "\u2022 Apple Inc.",
            "\u2022 Samsung Electronics Co., Ltd.",
            "Sales to these customers fell in 2022 because demand for",
            "smartphones weakened.",
            ("Customer | 2022 | 2021", True),
            ("Apple | 20% | 25%", True),
        )
    )

    assert [(passage.heading, passage.text, passage.table) for passage in passages] == [
        (
            "Customers",
            "Our largest customers include the following companies:\n\u2022 Apple Inc.\n"
            "\u2022 Samsung Electronics Co., Ltd.",
            False,
        ),
        (
            "Customers",
            "Sales to these customers fell in 2022 because demand for smartphones weakened.",
            False,
        ),
        ("Customers", "Customer | 2022 | 2021\nApple | 20% | 25%", True),
    ]


REPORT = [
    "Target accounted for 12% of our net sales, and our target market is retail.",
    "We compete with Huawei and with the Board of Directors of nobody.",
    "General Motors buys our seats. Our general and administrative costs rose.",
    "Ford Credit provides financing to our dealers.",
    "Taiwan Semiconductor Manufacturing Company Limited (\u201cTSMC\u201d) makes our wafers.",
    "Our revenue rose as one customer grew.",
    "Our customers include Walmart and Target, and Huawei competes with us.",
]


def finder(filer: str = "Ford Motor Company") -> NameFinder:
    return NameFinder(
        known=KnownNames(full=frozenset({"target", "general motors"}), other=frozenset()),
        common=common_terms() | {"board of directors"},
        vocabulary=vocabulary(REPORT),
        filer_names=[filer],
        texts=REPORT,
    )


def test_names_are_proper_nouns_known_companies_or_defined_acronyms() -> None:
    names = finder()

    # "Target" starts the sentence, but it is a known company standing alone.
    assert names.find(REPORT[0]) == ["Target"]
    assert names.find(REPORT[1]) == ["Huawei"]
    assert names.find(REPORT[2]) == ["General Motors"]
    # The filer's own units are not counterparties.
    assert names.find(REPORT[3]) == []
    assert names.find("TSMC supplies us.") == ["TSMC"]
    assert names.find("EUV tools use NAND.") == []
    # A lone sentence-initial word needs the report to capitalize it mid-sentence too.
    assert names.find("Capitalizing on demand, we grew.") == []
    assert names.find("Huawei is a customer.") == ["Huawei"]
    # Sentences end inside capitalized runs: "Europe. Our Internet address".
    assert names.find("We sell in Europe. Our Internet address is example.com.") == []


def test_passages_are_selected_for_a_named_relationship_or_a_concentration() -> None:
    names = finder()

    assert signals("We compete with Huawei.", None, names).selected
    assert not signals("Huawei was founded in 1987.", None, names).selected
    assert signals("Huawei was founded in 1987.", "Competition", names).selected
    concentration = signals("One customer accounted for 17% of revenue.", None, names)
    assert concentration.selected
    assert concentration.names == []
    assert not signals("Revenue rose 17% on higher volumes.", None, names).selected
