import math
from datetime import UTC, date, datetime

import polars as pl

from disprop.network import LINK_EVIDENCE_SCHEMA, LINKS_SCHEMA
from disprop.pairs import confirmed_delistings, event_pairs, links_at, with_attributes

MOMENT = datetime(2022, 5, 3, 20, tzinfo=UTC)
DAY0 = date(2022, 5, 4)


def at(year: int, month: int = 1) -> datetime:
    return datetime(year, month, 1, tzinfo=UTC)


def period(link_id: str, link_type: str, a: int, b: int, start: datetime, end: datetime) -> dict:
    return {
        "link_id": link_id,
        "link_type": link_type,
        "a_cik": a,
        "a_external": None,
        "b_cik": b,
        "b_external": None,
        "period": 1,
        "valid_from": start,
        "valid_to": end,
        "end": "not_renewed",
        "reports": 1,
        "disclosed_by_a": True,
        "disclosed_by_b": False,
    }


PERIODS = pl.DataFrame(
    [
        # The Source (1) supplies 2 and buys from 3, and competes with 4.
        period("s12", "supply", 1, 2, at(2021), at(2023)),
        period("s31", "supply", 3, 1, at(2021), at(2023)),
        period("c14", "competition", 1, 4, at(2021), at(2023)),
        # Not open at the moment: lapsed before it, or known only after it.
        period("s15", "supply", 1, 5, at(2019), at(2021)),
        period("s16", "supply", 1, 6, at(2022, 6), at(2024)),
        # Its Target's delisting was confirmed only after the moment, so it was open then.
        period("s17", "supply", 1, 7, at(2021), at(2023)),
        # Its Target's delisting was confirmed before the moment.
        period("s18", "supply", 1, 8, at(2021), at(2023)),
    ],
    schema=LINKS_SCHEMA,
)
FILINGS = pl.DataFrame(
    {
        "cik": [7, 7, 8, 8],
        "form": ["25-NSE", "15-12B", "25-NSE", "15-12B"],
        "accepted_at": [at(2022, 4), at(2022, 7), at(2022, 2), at(2022, 3)],
    }
)


def test_targets_are_the_firms_linked_then_each_by_its_relation_to_the_source() -> None:
    events = pl.DataFrame({"event_id": ["e"], "cik": [1], "moment": [MOMENT]})

    found = links_at(events, PERIODS, confirmed_delistings(FILINGS))

    assert sorted(found.select("cik", "role").rows()) == [
        (2, "customer"),
        (3, "supplier"),
        (4, "competitor"),
        (7, "customer"),
    ]


def evidence(link_id: str, discloser: int, accepted: datetime, **fields: object) -> dict:
    row = dict.fromkeys(LINK_EVIDENCE_SCHEMA)
    return row | {
        "link_id": link_id,
        "link_type": "supply",
        "a_cik": 1,
        "b_cik": 2,
        "discloser": discloser,
        "accession": f"{discloser}-{accepted.year}",
        "accepted_at": accepted,
        "records": 1,
        **fields,
    }


def test_attributes_are_the_strongest_of_each_sides_latest_evidence_known_then() -> None:
    pairs = pl.DataFrame(
        {"event_id": ["e"], "source_cik": [1], "cik": [2], "link_id": ["s12"], "moment": [MOMENT]}
    )
    rows = pl.DataFrame(
        [
            evidence("s12", 1, at(2021, 3), supplier_dependency="largest_customer", flow="goods"),
            evidence("s12", 1, at(2022, 3), supplier_dependency="mentioned", flow="goods"),
            evidence("s12", 2, at(2021, 9), customer_dependency="sole_source", flow="unknown"),
            # Filed after the moment: unknown at the Event.
            evidence("s12", 2, at(2022, 9), customer_dependency="mentioned", specificity="generic"),
        ],
        schema=LINK_EVIDENCE_SCHEMA,
    )

    found = with_attributes(pairs, rows).row(0, named=True)

    assert found["supplier_dependency"] == "mentioned"
    assert found["customer_dependency"] == "sole_source"
    assert found["specificity"] is None and found["flow"] == "goods"
    assert found["disclosed_by_source"] and found["disclosed_by_target"]


def test_control_firms_are_the_nearest_unlinked_industry_peers_without_events_of_their_own() -> (
    None
):
    previous = date(2022, 5, 3)

    def firm(cik: int, cap: float, close: float, sic: str = "3674") -> list[dict]:
        return [
            {
                "session": day,
                "cik": cik,
                "in_universe": True,
                "sic": sic,
                "market_cap": cap,
                "close": close,
            }
            for day in (previous, DAY0)
        ]

    universe = pl.DataFrame(
        [
            *firm(1, 100e9, 50),  # the Source
            *firm(2, 10e9, 40),  # its Customer, the Target
            *firm(3, 10.5e9, 30),  # its Supplier, linked, so never a control
            *firm(10, 11e9, 20),
            *firm(11, 9e9, 20),
            *firm(12, 10.2e9, 4),  # below $5
            *firm(13, 10.1e9, 20),  # with an Event of its own that day
            *firm(14, 30e9, 20),  # beyond the size tolerance
            *firm(15, 10e9, 20, sic="2834"),  # another industry
        ]
    )
    events = pl.DataFrame(
        {
            "event_id": ["e"],
            "cik": [1],
            "first_accepted_at": [MOMENT],
            "day0": [DAY0],
            "window_end": [DAY0],
        }
    )
    every_event = pl.DataFrame({"cik": [1, 13], "day0": [DAY0, DAY0], "window_end": [DAY0, DAY0]})

    sessions = pl.DataFrame(
        {
            "session": [previous, DAY0],
            "close_at": [
                datetime(2022, 5, 3, 20, tzinfo=UTC),
                datetime(2022, 5, 4, 20, tzinfo=UTC),
            ],
        }
    )
    # The Customer files an 8-K the market first reacts to on Day 0; a headline names the Supplier
    # that morning, and the headlines began long before.
    filed = pl.DataFrame({"cik": [2, 11], "reacting": [DAY0, previous]})
    headlines = pl.DataFrame(
        {
            "cik": [99, 3, 10],
            "created_at": [
                datetime(2021, 1, 4, 14, tzinfo=UTC),
                datetime(2022, 5, 4, 13, 31, tzinfo=UTC),
                datetime(2022, 5, 3, 19, tzinfo=UTC),
            ],
        }
    )

    pairs = event_pairs(
        events,
        PERIODS.filter(pl.col("link_id").is_in(["s12", "s31"])),
        confirmed_delistings(FILINGS),
        pl.DataFrame(schema=LINK_EVIDENCE_SCHEMA),
        universe,
        every_event,
        filed,
        headlines,
        sessions,
    )

    controls = pairs.filter(pl.col("role") == "control", pl.col("matched_cik") == 2).sort("rank")
    assert controls.get_column("cik").to_list() == [10, 11]
    assert controls.get_column("size_distance").to_list() == [
        abs(math.log(11e9) - math.log(10e9)),
        abs(math.log(9e9) - math.log(10e9)),
    ]
    targets = pairs.filter(pl.col("role") != "control")
    assert sorted(targets.select("cik", "role").rows()) == [(2, "customer"), (3, "supplier")]
    # Linked in a second role, the Target keeps the same candidates, each once.
    twice = event_pairs(
        events,
        pl.concat(
            [
                PERIODS.filter(pl.col("link_id") == "s12"),
                pl.DataFrame(
                    [period("c12", "competition", 1, 2, at(2021), at(2023))], schema=LINKS_SCHEMA
                ),
            ]
        ),
        confirmed_delistings(FILINGS),
        pl.DataFrame(schema=LINK_EVIDENCE_SCHEMA),
        universe,
        every_event,
        filed,
        headlines,
        sessions,
    )
    ranked = twice.filter(pl.col("role") == "control").sort("rank")
    assert ranked.select("cik", "rank").rows() == [(3, 1), (10, 2), (11, 3)]
    assert sorted(twice.filter(pl.col("role") != "control").get_column("role")) == [
        "competitor",
        "customer",
    ]
    assert not targets.get_column("own_event").any()
    news = {(cik, role): (filing, headline) for cik, role, filing, headline in pairs.select(
        "cik", "role", "own_filing", "own_headline"
    ).rows()}  # fmt: skip
    assert news[(2, "customer")] == (True, False)
    assert news[(3, "supplier")] == (False, True)
    # Control 10's headline came before the window, control 11's filing reached the session before.
    assert news[(10, "control")] == (False, False) and news[(11, "control")] == (False, False)
    # Before the headlines begin, whether a firm had one is unknown.
    early = event_pairs(
        events,
        PERIODS.filter(pl.col("link_id").is_in(["s12", "s31"])),
        confirmed_delistings(FILINGS),
        pl.DataFrame(schema=LINK_EVIDENCE_SCHEMA),
        universe,
        every_event,
        filed,
        headlines.filter(pl.col("cik") == 3),
        sessions,
    )
    assert early.get_column("own_headline").null_count() == early.height
