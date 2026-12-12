from datetime import UTC, datetime

import polars as pl

from disprop.network import (
    LINK_EVIDENCE_SCHEMA,
    add_months,
    link_attributes,
    link_evidence,
    renewal_deadline,
    validity_periods,
)
from disprop.steps.network import links_known_at
from disprop.steps.resolution import RESOLVED_SCHEMA

SKYWORKS, APPLE, QORVO = 4127, 320193, 1604778


def moment(year: int, month: int, day: int) -> datetime:
    return datetime(year, month, day, 21, tzinfo=UTC)


def resolved(
    filer: int,
    accession: str,
    accepted_at: datetime,
    passage: int,
    role: str,
    counterparty: int | None,
    key: str,
    **attributes: object,
) -> dict[str, object]:
    return {
        "cik": filer,
        "accession": accession,
        "accepted_at": accepted_at,
        "passage": passage,
        "counterparty": key.title(),
        "role": role,
        "flow": "unknown" if role != "competitor" else "not_applicable",
        "revenue_share": None,
        "supplier_dependency": "mentioned" if role != "competitor" else "not_applicable",
        "customer_dependency": "mentioned" if role != "competitor" else "not_applicable",
        "specificity": "unknown" if role != "competitor" else "not_applicable",
        "prominence": "not_applicable" if role != "competitor" else "listed",
        "quote": f"quote {passage}",
        "counterparty_key": key,
        "counterparty_cik": counterparty,
        "resolution": "chosen" if counterparty else "no_candidates",
        "candidates": 1 if counterparty else 0,
        "match": "alias" if counterparty else None,
        **attributes,
    }


def frame(*rows: dict[str, object]) -> pl.DataFrame:
    return pl.DataFrame(list(rows), schema=RESOLVED_SCHEMA)


def test_both_firms_disclosures_of_a_link_share_its_nodes_and_identifier() -> None:
    evidence = link_evidence(
        frame(
            # Skyworks sells to Apple, Apple buys from Skyworks: one Supply link.
            resolved(SKYWORKS, "s21", moment(2021, 2, 4), 3, "customer", APPLE, "apple"),
            resolved(APPLE, "a21", moment(2021, 10, 29), 8, "supplier", SKYWORKS, "skyworks"),
            # Each names the other as a competitor: one Competition link.
            resolved(SKYWORKS, "s21", moment(2021, 2, 4), 5, "competitor", QORVO, "qorvo"),
            resolved(QORVO, "q21", moment(2021, 5, 19), 2, "competitor", SKYWORKS, "skyworks"),
            # A supplier without SEC filings is an External entity.
            resolved(SKYWORKS, "s21", moment(2021, 2, 4), 6, "supplier", None, "tsmc"),
        )
    )
    links = evidence.group_by(
        "link_id", "link_type", "a_cik", "a_external", "b_cik", "b_external"
    ).agg(pl.col("discloser").sort())
    rows = sorted(links.drop("link_id").rows(), key=str)
    assert rows == sorted(
        [
            ("supply", SKYWORKS, None, APPLE, None, [SKYWORKS, APPLE]),
            ("competition", SKYWORKS, None, QORVO, None, [SKYWORKS, QORVO]),
            ("supply", None, "tsmc", SKYWORKS, None, [SKYWORKS]),
        ],
        key=str,
    )


def test_a_reports_evidence_keeps_its_strongest_statements() -> None:
    evidence = link_evidence(
        frame(
            resolved(SKYWORKS, "s21", moment(2021, 2, 4), 3, "customer", APPLE, "apple"),
            resolved(
                SKYWORKS,
                "s21",
                moment(2021, 2, 4),
                9,
                "customer",
                APPLE,
                "apple",
                flow="goods",
                revenue_share=59.0,
                supplier_dependency="largest_customer",
                specificity="specific",
            ),
            resolved(
                SKYWORKS,
                "s21",
                moment(2021, 2, 4),
                12,
                "customer",
                APPLE,
                "apple",
                revenue_share=56.0,
            ),
        )
    )
    assert evidence.schema == pl.Schema(LINK_EVIDENCE_SCHEMA)
    [row] = evidence.rows(named=True)
    assert row["records"] == 3
    assert row["passages"] == [3, 9, 12]
    assert row["flow"] == "goods"
    assert row["revenue_share"] == 59.0
    assert row["supplier_dependency"] == "largest_customer"
    assert row["customer_dependency"] == "mentioned"
    assert row["specificity"] == "specific"
    assert row["prominence"] == "not_applicable"


def test_add_months_keeps_the_day_within_the_month() -> None:
    assert add_months(moment(2021, 1, 31), 1) == moment(2021, 2, 28)
    assert add_months(moment(2021, 2, 4), 15) == moment(2022, 5, 4)


def test_evidence_lapses_at_the_later_next_report_or_expires_after_15_months() -> None:
    reports = {
        SKYWORKS: [moment(2021, 2, 4), moment(2022, 2, 3)],
        APPLE: [moment(2020, 10, 30), moment(2021, 10, 29)],
    }
    assert renewal_deadline(moment(2021, 2, 4), [SKYWORKS, APPLE], reports) == (
        moment(2022, 2, 3),
        "not_renewed",
    )
    # Apple's next report is not filed yet, and a firm whose reports are not read does not count.
    assert renewal_deadline(moment(2021, 11, 1), [SKYWORKS, APPLE, QORVO], reports) == (
        moment(2023, 2, 1),
        "expired",
    )


def evidence_rows(
    *rows: tuple[int, datetime], a: int = SKYWORKS, b: int | None = APPLE
) -> pl.DataFrame:
    return pl.DataFrame(
        [
            {
                "link_id": "l1",
                "link_type": "supply",
                "a_cik": a,
                "a_external": None,
                "b_cik": b,
                "b_external": None if b is not None else "tsmc",
                "discloser": discloser,
                "accepted_at": accepted_at,
            }
            for discloser, accepted_at in rows
        ]
    )


REPORTS = pl.DataFrame(
    {
        "cik": [SKYWORKS] * 4 + [APPLE] * 3,
        "accepted_at": [
            moment(2020, 2, 5),
            moment(2021, 2, 4),
            moment(2022, 2, 3),
            moment(2023, 2, 2),
            moment(2020, 10, 30),
            moment(2021, 10, 29),
            moment(2022, 10, 28),
        ],
    }
)
NO_ENDS = pl.DataFrame(schema={"cik": pl.Int64, "ended_at": pl.Datetime("us", "UTC")})


def periods(evidence: pl.DataFrame, ends: pl.DataFrame = NO_ENDS) -> list[tuple]:
    return (
        validity_periods(evidence, REPORTS, ends)
        .select(
            "period", "valid_from", "valid_to", "end", "reports", "disclosed_by_a", "disclosed_by_b"
        )
        .rows()
    )


def test_a_link_lasts_while_either_firm_reconfirms_it_and_starts_again_after_a_gap() -> None:
    evidence = evidence_rows(
        (SKYWORKS, moment(2020, 2, 5)),
        # Apple's next report re-confirms it, and Skyworks' next one again.
        (APPLE, moment(2020, 10, 30)),
        (SKYWORKS, moment(2021, 2, 4)),
        # Neither firm's next reports mention it; Skyworks names Apple again in 2023.
        (SKYWORKS, moment(2023, 2, 2)),
    )
    assert periods(evidence) == [
        (1, moment(2020, 2, 5), moment(2022, 2, 3), "not_renewed", 3, True, True),
        (2, moment(2023, 2, 2), moment(2024, 5, 2), "expired", 1, True, False),
    ]


def test_a_delisting_ends_the_link_and_later_evidence_is_ignored() -> None:
    evidence = evidence_rows((SKYWORKS, moment(2021, 2, 4)), (SKYWORKS, moment(2023, 2, 2)))
    ends = pl.DataFrame({"cik": [APPLE], "ended_at": [moment(2021, 6, 1)]})
    assert periods(evidence, ends) == [
        (1, moment(2021, 2, 4), moment(2021, 6, 1), "delisted", 1, True, False),
    ]


def test_a_link_to_an_external_entity_depends_on_the_filers_reports_alone() -> None:
    evidence = evidence_rows((SKYWORKS, moment(2021, 2, 4)), b=None)
    assert periods(evidence) == [
        (1, moment(2021, 2, 4), moment(2022, 2, 3), "not_renewed", 1, True, False),
    ]


def test_a_delisting_ends_links_only_once_its_deregistration_is_known() -> None:
    evidence = evidence_rows((SKYWORKS, moment(2021, 2, 4)))
    filings = pl.DataFrame(
        {
            "cik": [APPLE, APPLE, APPLE, APPLE],
            "form": ["25", "15-12B", "25-NSE", "15-12B"],
            # A notice confirmed weeks later, and a later one that replaces it.
            "accepted_at": [
                moment(2021, 6, 1),
                moment(2021, 7, 1),
                moment(2021, 9, 1),
                moment(2021, 9, 10),
            ],
        }
    )
    sic_history = pl.DataFrame({"cik": [APPLE], "known_at": [moment(2010, 1, 1)], "sic": ["3571"]})

    def open_at(day: datetime) -> list[datetime]:
        periods = links_known_at(evidence, REPORTS, filings, sic_history, day)
        return periods.get_column("valid_to").to_list()

    # Open, and due to expire 15 months after its evidence while no next report is known.
    assert open_at(moment(2021, 6, 15)) == [moment(2022, 5, 4)]
    assert open_at(moment(2021, 7, 2)) == []
    # The whole table, built later, ends the link at the later notice instead.
    assert validity_periods(
        evidence, REPORTS, pl.DataFrame({"cik": [APPLE], "ended_at": [moment(2021, 9, 1)]})
    ).get_column("valid_to").to_list() == [moment(2021, 9, 1)]


def test_a_links_attributes_come_from_each_sides_latest_report() -> None:
    evidence = link_evidence(
        frame(
            resolved(
                SKYWORKS, "s21", moment(2021, 2, 4), 3, "customer", APPLE, "apple",
                flow="goods", revenue_share=59.0, supplier_dependency="largest_customer",
            ),
            resolved(SKYWORKS, "s22", moment(2022, 2, 3), 3, "customer", APPLE, "apple"),
            resolved(
                APPLE, "a21", moment(2021, 10, 29), 8, "supplier", SKYWORKS, "skyworks",
                customer_dependency="limited_sources",
            ),
        )
    )  # fmt: skip
    [row] = link_attributes(evidence).rows(named=True)
    assert (row["flow"], row["revenue_share"], row["supplier_dependency"]) == (
        "unknown",
        None,
        "mentioned",
    )
    assert row["customer_dependency"] == "limited_sources"
