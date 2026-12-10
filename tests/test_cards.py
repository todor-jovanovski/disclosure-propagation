from datetime import UTC, date, datetime

import polars as pl

from disprop.steps.cards import (
    STATEMENT_COUNTERPARTIES_SCHEMA,
    assemble_cards,
    named_counterparties,
)
from disprop.steps.events import EVENTS_SCHEMA
from disprop.steps.novelty import NOVELTY_SCHEMA
from disprop.steps.statements import SHOCK_STATEMENTS_SCHEMA

AT = datetime(2022, 11, 3, 12, tzinfo=UTC)


def statement(number: int, *parties: tuple[str, str], verified: bool = True) -> dict[str, object]:
    return {
        "cik": 1, "accession": "q3", "accepted_at": AT, "window": 0, "statement": number,
        "quote": f"Quote {number} naming {', '.join(name for name, _ in parties)}.",
        "channel": "demand", "subject": "737 shipsets", "quantity_direction": "up",
        "tone": "positive", "scope": "firm_specific", "timing": "realized", "magnitude": "major",
        "stated_change": "up 30 percent", "control_subtype": "not_applicable",
        "counterparties": [{"name": name, "role": role} for name, role in parties],
        "quote_verified": verified, "counterparties_found": True,
    }  # fmt: skip


STATEMENTS = pl.DataFrame(
    [
        statement(0, ("Boeing", "customer")),
        statement(1, ("The Boeing Company", "customer"), ("Airbus", "customer")),
        statement(2, ("[Company] Europe", "other")),
        statement(3, ("Boeing", "customer"), verified=False),
    ],
    schema=SHOCK_STATEMENTS_SCHEMA,
)


def test_each_counterparty_is_resolved_once_from_the_quotes_that_use_it() -> None:
    named = named_counterparties(STATEMENTS.filter(pl.col("quote_verified")))
    assert [(party.key, party.name, [n for n, _ in party.quotes]) for party in named] == [
        ("airbus", "Airbus", [1]),
        ("boeing", "Boeing", [0, 1]),
    ]


def test_cards_hold_verified_statements_with_novelty_counterparties_and_the_events_kind() -> None:
    events = pl.DataFrame(
        [
            {
                "event_id": "q3", "cik": 1, "event_class": "earnings", "material_kinds": [],
                "event_date": date(2022, 11, 3), "filing_lag": 0, "day0": date(2022, 11, 3),
                "day0_basis": "acceptance", "window_end": date(2022, 11, 3),
                "first_accepted_at": AT, "accessions": ["q3"],
            }
        ],
        schema=EVENTS_SCHEMA,
    )  # fmt: skip
    novelty = pl.DataFrame(
        [
            {"cik": 1, "event_id": "q3", "accession": "q3", "statement": n, "channel": "demand",
             "novelty": novelty, "model_novelty": novelty, "matched_accession": None,
             "matched_statement": None, "earlier_statements": 0}
            for n, novelty in ((0, "changed"), (1, "new"), (2, "new"))
        ],
        schema=NOVELTY_SCHEMA,
    )  # fmt: skip
    counterparties = pl.DataFrame(
        [
            {"cik": 1, "accession": "q3", "accepted_at": AT, "statement": 1, "name": "Airbus",
             "role": "customer", "counterparty_key": "airbus", "counterparty_cik": None,
             "resolution": "no_candidates", "candidates": 0, "match": None},
            {"cik": 1, "accession": "q3", "accepted_at": AT, "statement": 1,
             "name": "The Boeing Company", "role": "customer", "counterparty_key": "boeing",
             "counterparty_cik": 12927, "resolution": "chosen", "candidates": 1,
             "match": "exact"},
        ],
        schema=STATEMENT_COUNTERPARTIES_SCHEMA,
    )  # fmt: skip

    cards = assemble_cards(events, STATEMENTS, novelty, counterparties, {"q3": "scheduled_release"})

    assert cards.select("statement", "novelty", "release_kind").rows() == [
        (0, "changed", "scheduled_release"),
        (1, "new", "scheduled_release"),
        (2, "new", "scheduled_release"),
    ]
    by_statement = dict(cards.select("statement", "counterparties").iter_rows())
    assert by_statement[0] == []
    assert sorted(party["key"] for party in by_statement[1]) == ["airbus", "boeing"]
    assert {party["key"]: party["cik"] for party in by_statement[1]} == {
        "airbus": None,
        "boeing": 12927,
    }
