from datetime import UTC, datetime

from disprop.documents import Block
from disprop.entities import (
    Alias,
    Resolver,
    acronyms,
    first_word,
    normalize_name,
    short_form,
    subsidiary_names,
)


def test_names_normalize_across_legal_forms_case_and_punctuation() -> None:
    assert normalize_name("Taiwan Semiconductor Manufacturing Company Limited") == normalize_name(
        "TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD"
    )
    assert normalize_name("HEXCEL CORP /DE/") == "hexcel"
    assert normalize_name("Procter & Gamble Co.") == "procter and gamble"
    assert normalize_name("ASML Holding N.V.") == "asml holding"
    assert normalize_name("Amazon.com, Inc.") == "amazon com"
    assert normalize_name("The Boeing Company") == "boeing"
    assert normalize_name("Inc.") == ""
    assert short_form("micron technology") == "micron"
    assert short_form("cardinal health") == "cardinal health"
    assert acronyms("TAIWAN SEMICONDUCTOR MANUFACTURING CO LTD") == {"TSMC", "TSM"}
    assert acronyms("Advanced Micro Devices, Inc.") == {"AMD"}
    assert acronyms("Apple Inc.") == set()
    assert acronyms("ENEL AMERICAS S.A.") == {"EA"}
    assert acronyms("Koninklijke Philips N.V.") == {"KP"}
    assert acronyms("Eni S.p.A.") == set()
    assert acronyms("A.O. Smith Corp") == {"AOS"}


def test_a_first_word_names_a_company_unless_short_a_connector_or_its_short_form() -> None:
    assert first_word(normalize_name("DELTA AIR LINES, INC.")) == "delta"
    assert first_word(normalize_name("Ford Motor Co")) == "ford"
    assert first_word(normalize_name("Costco Wholesale Corp")) == "costco"
    assert first_word(normalize_name("Micron Technology, Inc.")) is None
    assert first_word(normalize_name("Apple Inc.")) is None
    assert first_word(normalize_name("GE HealthCare Technologies Inc.")) is None
    assert first_word(normalize_name("3D Systems Corp")) is None
    assert first_word("of counsel group") is None


def test_subsidiary_lists_yield_names_without_jurisdictions_or_headers() -> None:
    blocks = [
        Block("EX-21.1 5 exhibit21.htm EX-21.1"),
        Block("Subsidiaries of Apple Inc.*"),
        Block("Name | Jurisdiction of Incorporation", table=True),
        Block("Apple Operations International Limited | Ireland", table=True),
        Block("\u2022 Aetna Card Solutions, LLC (Connecticut)"),
        Block("Spirit AeroSystems France SARL - France"),
        Block("Continental Life Insurance Company of Brentwood, Tennessee"),
        Block("(fka Voltaire (UK) Ltd.)"),
        Block("* Other subsidiaries are omitted pursuant to Item 601(b)(21)(ii)."),
    ]

    assert subsidiary_names(blocks) == [
        "Apple Operations International Limited",
        "Aetna Card Solutions, LLC",
        "Spirit AeroSystems France SARL",
        "Continental Life Insurance Company of Brentwood",
    ]


def at(year: int, month: int = 1) -> datetime:
    return datetime(year, month, 1, tzinfo=UTC)


def alias(cik: int, name: str, kind: str, **dates: datetime | None) -> Alias:
    return Alias(
        cik=cik,
        name=name,
        key=normalize_name(name) if kind != "acronym" else name.lower(),
        kind=kind,
        valid_from=dates.get("valid_from"),
        valid_to=dates.get("valid_to"),
        known_at=dates.get("known_at", dates.get("valid_from")),
    )


def test_candidates_are_dated_exact_alias_and_fuzzy_matches() -> None:
    resolver = Resolver(
        [
            alias(1, "Cencora, Inc.", "name", valid_from=at(2023, 8)),
            alias(1, "AMERISOURCEBERGEN CORP", "name", valid_to=at(2023, 8)),
            alias(2, "ADVANCED MICRO DEVICES INC", "name"),
            alias(2, "AMD", "acronym"),
            alias(2, "Xilinx, Inc.", "subsidiary", valid_from=at(2022, 3)),
            alias(3, "XILINX INC", "name"),
        ]
    )

    def found(name: str, moment: datetime) -> list[tuple[int, str]]:
        return [(c.cik, c.match) for c in resolver.candidates(name, moment)]

    assert found("AmerisourceBergen Corporation", at(2022)) == [(1, "exact")]
    # Before the rename the name is the company's name, not yet a former one.
    assert [c.kind for c in resolver.candidates("AmerisourceBergen", at(2022))] == ["name"]
    # A former name still matches, as an alias, after the rename.
    assert found("AmerisourceBergen", at(2024)) == [(1, "alias")]
    assert [c.kind for c in resolver.candidates("AmerisourceBergen", at(2024))] == ["former_name"]
    # A name is no candidate before it was known.
    assert found("Cencora", at(2022)) == []
    assert found("Cencora", at(2024)) == [(1, "exact")]
    assert found("AMD", at(2021)) == [(2, "alias")]
    assert found("Xilinx", at(2021)) == [(3, "exact")]
    assert found("Xilinx", at(2023)) == [(3, "exact"), (2, "alias")]
    assert found("Advanced Micro Device", at(2021)) == [(2, "fuzzy")]


def test_a_first_word_offers_each_company_it_begins() -> None:
    resolver = Resolver(
        [
            alias(1, "DELTA AIR LINES, INC.", "name"),
            Alias(1, "DELTA AIR LINES, INC.", "delta", "first_word", None, None, None),
            alias(2, "Delta Apparel, Inc.", "name"),
            Alias(2, "Delta Apparel, Inc.", "delta", "first_word", None, None, None),
        ]
    )

    found = resolver.candidates("Delta", at(2022))

    assert sorted((c.cik, c.kind, c.match) for c in found) == [
        (1, "first_word", "alias"),
        (2, "first_word", "alias"),
    ]


def test_equally_similar_names_are_cut_in_alias_order() -> None:
    # Each scores 0.5 against "gold"; only the two-word ones share its last trigram, "ld ".
    names = ["Goldab", "Gold Abcd", "Goldcd", "Gold Cdef", "Goldef", "Gold Efgh", "Goldgh"]
    resolver = Resolver(alias(cik, name, "name") for cik, name in enumerate(names, start=1))

    found = resolver.candidates("Gold", at(2021), fuzzy_limit=5)

    assert [(c.cik, c.score) for c in found] == [(cik, 0.5) for cik in range(1, 6)]
