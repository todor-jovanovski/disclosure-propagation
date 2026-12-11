from datetime import UTC, datetime

import polars as pl
import pytest

from disprop.resolution import (
    MAX_CANDIDATES,
    RESOLUTION_TASK,
    CandidateCompany,
    Resolution,
    chosen,
    money,
    ranked,
    render,
)
from disprop.steps.links import LINK_RECORDS_SCHEMA
from disprop.steps.resolution import Mention, mentions, names_at, resolve_records

FILED = datetime(2021, 2, 4, 21, 0, tzinfo=UTC)
FILER = 4127


def company(
    cik: int, match: str, symbol: str | None = None, cap: float | None = None
) -> CandidateCompany:
    return CandidateCompany(
        cik=cik,
        name=f"Company {cik}",
        alias=f"Alias {cik}",
        alias_kind="short_name",
        match=match,
        industry="Semiconductors & Related Devices",
        symbol=symbol,
        market_cap=cap,
    )


def record(passage: int, counterparty: str, role: str = "customer") -> dict[str, object]:
    return {
        "cik": FILER,
        "accession": "0000004127-21-000058",
        "accepted_at": FILED,
        "passage": passage,
        "counterparty": counterparty,
        "role": role,
        "flow": "goods",
        "revenue_share": None,
        "supplier_dependency": "mentioned",
        "customer_dependency": "mentioned",
        "specificity": "unknown",
        "prominence": "not_applicable",
        "quote": f"we sell to {counterparty}",
        "quote_verified": True,
        "name_found": True,
    }


def records(*rows: dict[str, object]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=LINK_RECORDS_SCHEMA)


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (2.23e12, "$2.2 trillion"),
        (57.34e9, "$57 billion"),
        (351e6, "$350 million"),
        (512_000.0, "$510,000"),
    ],
)
def test_money_rounds_to_two_significant_figures(value: float, text: str) -> None:
    assert money(value) == text


def test_candidates_rank_exact_then_alias_then_fuzzy_and_listed_and_larger_first() -> None:
    order = ranked(
        [
            company(1, "fuzzy", "AAA", 9e12),
            company(2, "alias"),
            company(3, "alias", "CCC", 1e9),
            company(4, "exact", "DDD", 1e6),
            company(5, "alias", "EEE", 5e9),
        ]
    )
    assert [candidate.cik for candidate in order] == [4, 5, 3, 2, 1]


def test_a_name_with_many_matches_offers_the_best_ranked_ones() -> None:
    # Unlisted companies with low CIKs come first by alias order, before the listed ones.
    unlisted = [company(cik, "alias") for cik in range(1, MAX_CANDIDATES + 1)]
    listed = [company(1000 + cik, "alias", f"T{cik}", cik * 1e9) for cik in range(1, 4)]

    offered = ranked([*unlisted, *listed])

    assert len(offered) == MAX_CANDIDATES
    assert [candidate.cik for candidate in offered[:3]] == [1003, 1002, 1001]


def test_the_message_numbers_candidates_and_describes_them_as_of_the_filing() -> None:
    message = render(
        "Skyworks Solutions, Inc.",
        "10-K accepted 2021-02-04",
        "Apple",
        [(3, "Apple accounted for 59% of net revenue."), (9, "We sell to Apple.")],
        [company(320193, "alias", "AAPL", 2.2e12), company(1418121, "fuzzy")],
    )
    assert "Name: Apple" in message
    assert "[3] Apple accounted for 59% of net revenue." in message
    assert '[1] Company 320193; the name is a short form of "Alias 320193"; industry: ' in message
    assert "listed as AAPL, worth $2.2 trillion" in message
    assert '[2] Company 1418121; the name is only spelled like "Alias 1418121"' in message
    assert "not a listed operating company then" in message


def test_a_choice_outside_the_candidates_counts_as_none() -> None:
    candidates = [company(1, "exact"), company(2, "alias")]
    assert chosen(Resolution(candidate=2), candidates) == candidates[1]
    assert chosen(Resolution(candidate=3), candidates) is None
    assert chosen(Resolution(candidate=0), candidates) is None
    assert chosen(Resolution(candidate=None), candidates) is None


def test_the_output_schema_is_strict_for_structured_decoding() -> None:
    schema = RESOLUTION_TASK.output.model_json_schema()
    assert schema["additionalProperties"] is False
    assert schema["required"] == ["candidate"]


def test_mentions_group_a_reports_spellings_of_one_name() -> None:
    found = mentions(records(record(9, "Apple Inc."), record(3, "Apple"), record(4, "Inc.")))
    assert found == [Mention("apple", "Apple", [3, 9])]


def test_resolution_keeps_external_entities_and_drops_self_links() -> None:
    frame = records(
        record(3, "Apple"),
        record(4, "Foxconn", role="supplier"),
        record(5, "Skyworks"),
        record(6, "Samsung", role="competitor"),
        record(7, "Apple Inc."),
    )
    offers = {
        "apple": [company(320193, "alias", "AAPL", 2.2e12)],
        "skyworks": [company(FILER, "alias", "SWKS", 1e10)],
        "samsung": [company(1, "fuzzy")],
    }
    asked: list[str] = []

    def choose(mention: Mention, candidates: list[CandidateCompany]) -> CandidateCompany | None:
        asked.append(mention.key)
        return None if mention.key == "samsung" else candidates[0]

    resolved = resolve_records(frame, offers, choose)
    rows = resolved.select(
        "passage", "counterparty_key", "counterparty_cik", "resolution", "candidates", "match"
    ).rows()
    assert sorted(asked) == ["apple", "samsung", "skyworks"]
    assert rows == [
        (3, "apple", 320193, "chosen", 1, "alias"),
        (4, "foxconn", None, "no_candidates", 0, None),
        (6, "samsung", None, "none", 1, None),
        (7, "apple", 320193, "chosen", 1, "alias"),
    ]


def test_a_companys_name_is_the_one_valid_at_the_moment() -> None:
    aliases = pl.DataFrame(
        {
            "cik": [1, 1, 2],
            "name": ["Facebook Inc", "Meta Platforms, Inc.", "Other"],
            "kind": ["name", "name", "short_name"],
            "valid_from": [None, datetime(2021, 10, 28, tzinfo=UTC), None],
            "valid_to": [datetime(2021, 10, 28, tzinfo=UTC), None, None],
        }
    )
    assert names_at(aliases, [1, 2], datetime(2021, 2, 4, tzinfo=UTC)) == {1: "Facebook Inc"}
    assert names_at(aliases, [1], datetime(2022, 2, 4, tzinfo=UTC)) == {1: "Meta Platforms, Inc."}
    # On the rename day, the name it took.
    rename = datetime(2021, 10, 28, tzinfo=UTC)
    assert names_at(aliases, [1], rename) == {1: "Meta Platforms, Inc."}
