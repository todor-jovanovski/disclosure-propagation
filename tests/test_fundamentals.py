import math
from datetime import UTC, date, datetime
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from disprop.figures import Fact
from disprop.fundamentals import (
    H1_PAIRS_SCHEMA,
    REVENUE_GROWTH_SCHEMA,
    calendar_quarter,
    company_growth,
    h1_fit,
    h1_pairs,
    h1_panel,
    quarter_ends,
    quarter_moment,
)
from disprop.network import LINK_EVIDENCE_SCHEMA, LINKS_SCHEMA
from disprop.pairs import confirmed_delistings
from disprop.preregistration import NotFrozenError
from disprop.surprises import quarter_index


@pytest.mark.parametrize(
    ("period_end", "quarter"),
    [
        (date(2022, 9, 30), date(2022, 9, 30)),
        # A 53-week quarter ending days into the next month counts in the one it covers.
        (date(2022, 10, 1), date(2022, 9, 30)),
        (date(2022, 12, 31), date(2022, 12, 31)),
        # A retailer's quarter ending late in January is in the first calendar quarter.
        (date(2023, 1, 28), date(2023, 3, 31)),
        (date(2022, 10, 31), date(2022, 12, 31)),
    ],
)
def test_a_fiscal_quarter_counts_in_the_calendar_quarter_it_ends_in(
    period_end: date, quarter: date
) -> None:
    assert calendar_quarter(quarter_index(period_end)) == quarter


def fact(concept: str, start: date, end: date, value: float, filed: date) -> Fact:
    return Fact(concept, "USD", start, end, value, f"a-{filed}", filed)


def test_growth_is_the_log_change_from_the_year_ago_quarter_with_derived_fourth_quarters() -> None:
    facts = []
    for year, scale in ((2021, 100.0), (2022, 110.0)):
        quarters = [(date(year, 1, 1), date(year, 3, 31)), (date(year, 4, 1), date(year, 6, 30))]
        quarters.append((date(year, 7, 1), date(year, 9, 30)))
        for number, (start, end) in enumerate(quarters, 1):
            facts.append(fact("Revenues", start, end, scale * number, date(year, end.month + 1, 9)))
        # The fourth quarter is untagged: the year less its first nine months gives it.
        facts.append(
            fact("Revenues", date(year, 1, 1), date(year, 9, 30), scale * 6, date(year, 11, 9))
        )
        facts.append(
            fact(
                "Revenues", date(year, 1, 1), date(year, 12, 31), scale * 10, date(year + 1, 2, 20)
            )
        )

    found = pl.DataFrame(company_growth(7, facts), schema=REVENUE_GROWTH_SCHEMA)

    assert found.get_column("quarter").to_list() == [
        date(2022, 3, 31),
        date(2022, 6, 30),
        date(2022, 9, 30),
        date(2022, 12, 31),
    ]
    fourth = found.row(3, named=True)
    assert (fourth["revenue"], fourth["year_ago"]) == (440.0, 400.0)
    assert fourth["source"] == fourth["year_ago_source"] == "derived"
    assert fourth["growth"] == pytest.approx(math.log(1.1))
    assert fourth["filed"] == date(2023, 2, 20)
    assert found.get_column("concept").unique().to_list() == ["Revenues"]


def test_quarters_close_at_the_end_of_their_last_day_in_eastern_time() -> None:
    assert quarter_ends(date(2021, 2, 3), date(2021, 12, 30)) == [
        date(2021, 3, 31),
        date(2021, 6, 30),
        date(2021, 9, 30),
    ]
    assert quarter_moment(date(2021, 3, 31)) == datetime(2021, 4, 1, 3, 59, 59, 999999, tzinfo=UTC)


def at(year: int, month: int = 1, day: int = 1) -> datetime:
    return datetime(year, month, day, tzinfo=UTC)


def link(
    link_id: str, a: int, b: int, start: datetime, end: datetime, kind: str = "supply"
) -> dict:
    return {
        "link_id": link_id, "link_type": kind, "a_cik": a, "a_external": None, "b_cik": b,
        "b_external": None, "period": 1, "valid_from": start, "valid_to": end,
        "end": "not_renewed", "reports": 1, "disclosed_by_a": True, "disclosed_by_b": False,
    }  # fmt: skip


def test_pairs_are_supply_links_open_at_the_quarter_end_with_ranked_unlinked_peers() -> None:
    # Supplier 1 sells to Customer 9 through 2021; 2 to 6 are the Supplier's industry peers.
    periods = pl.DataFrame(
        [
            link("s19", 1, 9, at(2021, 2), at(2022, 2)),
            # Peer 5 competes with the Customer, so it is linked to it and no control.
            link("c59", 5, 9, at(2020), at(2023), "competition"),
        ],
        schema=LINKS_SCHEMA,
    )
    evidence = pl.DataFrame(
        [
            dict.fromkeys(LINK_EVIDENCE_SCHEMA)
            | {"link_id": "s19", "link_type": "supply", "a_cik": 1, "b_cik": 9, "discloser": 1,
               "accession": "r1", "accepted_at": at(2021, 2), "records": 1, "revenue_share": 18.0,
               "supplier_dependency": "largest_customer"},
        ],
        schema=LINK_EVIDENCE_SCHEMA,
    )  # fmt: skip
    caps = {1: 1e9, 2: 1.2e9, 3: 0.8e9, 4: 1e11, 5: 1.1e9, 6: 1.3e9, 9: 5e10}
    universe = pl.DataFrame(
        [
            {"session": session, "cik": cik, "in_universe": True,
             "sic": "2800" if cik == 9 else "3674", "market_cap": cap}
            for session in (date(2021, 6, 30), date(2021, 9, 30), date(2021, 12, 31))
            for cik, cap in caps.items()
        ]
    )  # fmt: skip
    no_filings = pl.DataFrame(
        schema={"cik": pl.Int64(), "form": pl.String(), "accepted_at": pl.Datetime("us", "UTC")}
    )

    pairs = h1_pairs(
        [date(2021, 3, 31), date(2021, 12, 31), date(2022, 3, 31)],
        periods,
        confirmed_delistings(no_filings),
        evidence,
        universe,
    )

    assert pairs.schema == pl.Schema(H1_PAIRS_SCHEMA)
    # The Link has ended by the last quarter; the first has no session, so no industry or size.
    assert sorted(pairs.get_column("quarter").unique().to_list()) == [
        date(2021, 3, 31),
        date(2021, 12, 31),
    ]
    first = pairs.filter(pl.col("quarter") == date(2021, 3, 31))
    assert first.select("role", "sic3").rows() == [("supplier", None)]
    pairs = pairs.filter(pl.col("quarter") == date(2021, 12, 31))
    linked = pairs.filter(pl.col("role") == "supplier").row(0, named=True)
    assert (linked["cik"], linked["customer_cik"], linked["revenue_share"]) == (1, 9, 18.0)
    assert linked["supplier_dependency"] == "largest_customer" and linked["sic3"] == "367"
    controls = pairs.filter(pl.col("role") == "control").sort("rank")
    # Peer 4 is too large, peer 5 is linked to the Customer.
    assert controls.select("cik", "rank").rows() == [(2, 1), (3, 2), (6, 3)]
    assert controls.get_column("matched_cik").unique().to_list() == [1]


def test_the_panel_takes_the_first_three_controls_with_growth() -> None:
    quarter = date(2021, 12, 31)
    pairs = pl.DataFrame(
        [
            {"quarter": quarter, "cik": 1, "customer_cik": 9, "role": "supplier", "sic3": "367"},
            *(
                {"quarter": quarter, "cik": cik, "customer_cik": 9, "role": "control",
                 "matched_cik": 1, "rank": rank, "sic3": "367"}
                for rank, cik in enumerate((2, 3, 4, 5, 6), 1)
            ),
        ],
        schema=H1_PAIRS_SCHEMA,
    )  # fmt: skip
    growth = pl.DataFrame(
        {
            "cik": [1, 2, 4, 5, 6, 9],
            "quarter": [quarter] * 6,
            "growth": [0.2, 0.1, 0.0, -0.1, 0.3, 0.15],
        }
    )

    panel = h1_panel(pairs, growth)

    assert panel.filter(pl.col("role") == "control").get_column("cik").to_list() == [2, 4, 5]
    assert panel.get_column("customer_growth").unique().to_list() == [0.15]


def test_h1_recovers_linked_co_movement_and_its_dependency_gradient() -> None:
    generator = np.random.default_rng(3)
    rows = []
    for quarter in quarter_ends(date(2018, 1, 1), date(2023, 12, 31)):
        for customer in range(100, 130):
            customer_growth = generator.normal(0, 0.1)
            share = float(generator.uniform(5, 40))
            supplier = customer + 1000
            effect = 0.3 + 0.01 * share
            rows.append(
                {"quarter": quarter, "cik": supplier, "customer_cik": customer,
                 "role": "supplier", "sic3": str(customer % 5), "revenue_share": share,
                 "supplier_dependency": None,
                 "growth": effect * customer_growth + generator.normal(0, 0.05),
                 "customer_growth": customer_growth}
            )  # fmt: skip
            for control in range(3):
                rows.append(
                    {"quarter": quarter, "cik": supplier + 10_000 * (control + 1),
                     "customer_cik": customer, "role": "control", "sic3": str(customer % 5),
                     "revenue_share": None, "supplier_dependency": None,
                     "growth": generator.normal(0, 0.05), "customer_growth": customer_growth}
                )  # fmt: skip
    panel = pl.DataFrame(
        rows, schema_overrides={"revenue_share": pl.Float64, "supplier_dependency": pl.String}
    )

    fit, p_values = h1_fit(panel, {"mentioned": 2.0})

    estimates = dict(zip(fit.names, fit.coefficients, strict=True))
    assert estimates["customer_growth_x_linked"] == pytest.approx(0.3, abs=0.1)
    assert estimates["customer_growth_x_dependency"] == pytest.approx(0.01, abs=0.004)
    assert abs(estimates["customer_growth"]) < 0.05
    assert p_values["customer_growth_x_linked"] < 0.01
    assert p_values["customer_growth_x_dependency"] < 0.01


def test_the_h1_panel_waits_for_the_preregistration_tag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from disprop import preregistration
    from disprop.steps import fundamentals as step

    monkeypatch.setattr(preregistration, "checkout", lambda: tmp_path)
    with pytest.raises(NotFrozenError):
        step.H1_PANEL.compute(None, "development")  # type: ignore[arg-type]
