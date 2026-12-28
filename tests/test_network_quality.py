from datetime import UTC, date, datetime

import polars as pl
import pytest

from disprop.network_quality import (
    NETWORK_QUALITY_SCHEMA,
    concentration_pairs,
    coverage,
    member_name,
    tagged_customers,
)
from disprop.pipeline import Runner
from disprop.steps.concentration import CONCENTRATION_SCHEMA
from disprop.steps.sec import FILINGS_SCHEMA

MOMENT = datetime(2022, 2, 20, 18, tzinfo=UTC)


@pytest.mark.parametrize(
    ("member", "name"),
    [
        ("CardinalHealthInc", "Cardinal Health Inc"),
        ("AppleIncMember", "Apple Inc"),
        ("CVSHealth", "CVS Health"),
        ("Walmart", "Walmart"),
        ("CustomerA", None),
        ("CustomerOne", None),
        ("TwoCustomers", None),
        ("LargestCustomer", None),
        ("Customer10", None),
    ],
)
def test_a_member_names_a_company_or_nobody(member: str, name: str | None) -> None:
    assert member_name(member) == name


def _fact(member: str, share: float, year: int = 2021, **more: object) -> dict:
    return {
        "accession": "r1", "cik": 1, "form": "10-K", "accepted_at": MOMENT,
        "period_end": date(year, 12, 31), "quarters": 4, "member": member,
        "benchmark": "SalesRevenueNet", "risk_type": "CustomerConcentrationRisk", "share": share,
        **more,
    }  # fmt: skip


def test_pairs_take_the_latest_years_share_of_revenue() -> None:
    facts = pl.DataFrame(
        [
            _fact("Walmart", 0.20),
            _fact("Walmart", 0.30, 2020),
            _fact("Apple", 0.4, benchmark="AccountsReceivable", quarters=0),
            _fact("CustomerA", 0.5),
            _fact("Itself", 0.1),
        ],
        schema=CONCENTRATION_SCHEMA,
    )
    known = {"Walmart": 2, "Apple": 3, "Itself": 1}
    pairs = concentration_pairs(facts, lambda name, moment: known.get(name))
    rows = pairs.sort("customer_cik").select("cik", "customer_cik", "revenue_share").rows()
    assert rows == [(1, 2, pytest.approx(20.0)), (1, 3, None)]

    evidence = pl.DataFrame(
        {
            "link_type": ["supply", "supply"],
            "discloser": [1, 2],
            "a_cik": [1, 1],
            "b_cik": [2, 3],
            "accession": ["r1", "r1"],
            "revenue_share": [20.5, None],
        }
    )
    # The second Link is the other side's statement, so the filer's own report missed Apple.
    found = pl.DataFrame(tagged_customers(pairs, evidence, ["r1"]), schema=NETWORK_QUALITY_SCHEMA)
    overall = found.filter(pl.col("measure") == "tagged_customers", pl.col("year").is_null())
    assert overall.row(0, named=True)["value"] == 0.5 and overall.item(0, "count") == 2
    assert found.filter(measure="revenue_share").item(0, "value") == 1.0
    assert tagged_customers(pairs, evidence, []) == []


def test_coverage_counts_links_no_baseline_holds() -> None:
    links = pl.DataFrame(
        {
            "year": [2021] * 4,
            "link_type": ["supply", "supply", "competition", "competition"],
            "same_sic3": [False, None, True, False],
            "correlation_partner": [False, True, False, False],
            "product_peer": [None, False, True, False],
        }
    )
    rows = pl.DataFrame(coverage(links, 0.05), schema=NETWORK_QUALITY_SCHEMA)
    supply = rows.filter(link_type="supply")
    assert dict(supply.select("part", "value").iter_rows()) == {
        "same_sic3": 0.0, "correlation_partner": 0.5, "product_peer": 0.0, "none": 0.5,
    }  # fmt: skip
    assert rows.filter(part="lift").item(0, "value") == pytest.approx(10.0)


def test_the_network_is_compared_at_each_years_end(own_forecast_runner: Runner) -> None:
    from disprop.hypotheses_report import network_report

    tables = own_forecast_runner.context.tables
    assert tables.read("filings").schema == pl.Schema(FILINGS_SCHEMA)
    pairs = concentration_pairs(pl.DataFrame(schema=CONCENTRATION_SCHEMA), lambda *_: None)
    tables.write("concentration_pairs", "all", pairs, "test")
    own_forecast_runner.run("network_quality")
    found = tables.read("network_quality").filter(measure="coverage", link_type="supply")
    # Every company supplies the next one, in another industry and an odd distance away.
    industry = found.filter(part="same_sic3")
    assert industry.get_column("year").to_list() == [2016, 2017, 2018, 2019, 2020, 2021]
    assert (industry.get_column("value") == 0).all()
    assert (industry.get_column("count") == 23).all()
    report = network_report(tables)
    assert "| Supply, 2021 | 23 | 0.0% |" in report
