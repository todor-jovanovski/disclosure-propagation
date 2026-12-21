import io
import zipfile
from datetime import UTC, date, datetime

from disprop.steps.concentration import member_name, notes_periods, parse_notes


def archive() -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as bundle:
        bundle.writestr(
            "dim.tsv",
            "dimhash\tsegments\tsegt\n"
            "h1\tConcentrationRiskByBenchmark=SalesRevenueNet;ConcentrationRiskByType="
            "CustomerConcentrationRisk;MajorCustomers=CardinalHealthInc;\t\n"
            "h2\tMajorCustomers=CustomerA;ConcentrationRiskByType=CustomerConcentrationRisk;\t\n"
            "h3\tStatementBusinessSegmentsAxis=Retail;\t\n"
            "h4\tConcentrationRiskByType=MajorCustomersRisk;\t\n",
        )
        bundle.writestr(
            "num.tsv",
            "adsh\ttag\tversion\tddate\tqtrs\tuom\tdimh\tvalue\n"
            "0000001-16-000001\tConcentrationRiskPercentage1\tus-gaap/2015\t20151231\t4\tpure\th1\t0.23\n"
            "0000001-16-000001\tConcentrationRiskPercentage1\tus-gaap/2015\t20151231\t4\tpure\th2\t0.11\n"
            "0000001-16-000001\tRevenues\tus-gaap/2015\t20151231\t4\tUSD\th1\t1000\n"
            "0000001-16-000001\tConcentrationRiskPercentage1\tus-gaap/2015\t20151231\t4\tpure\th3\t0.5\n"
            "0000001-16-000001\tConcentrationRiskPercentage1\tus-gaap/2015\t20151231\t4\tpure\th4\t0.4\n",
        )
        bundle.writestr(
            "sub.tsv",
            "adsh\tcik\tname\tform\taccepted\n"
            "0000001-16-000001\t320193\tX\t10-K\t2016-02-26 16:05:00.0\n",
        )
    return buffer.getvalue()


def test_customer_concentration_facts_come_from_the_notes_members() -> None:
    facts = parse_notes(archive())

    assert facts.select("member", "benchmark", "share").sort("member").rows() == [
        ("CardinalHealthInc", "SalesRevenueNet", 0.23),
        ("CustomerA", None, 0.11),
    ]
    row = facts.row(0, named=True)
    assert row["cik"] == 320193 and row["quarters"] == 4 and row["period_end"] == date(2015, 12, 31)
    # 16:05 Eastern in winter.
    assert row["accepted_at"] == datetime(2016, 2, 26, 21, 5, tzinfo=UTC)
    assert member_name("CardinalHealthInc") == "Cardinal Health Inc"
    assert member_name("USGovernment") == "US Government" and member_name("L3Harris") == "L3Harris"


def test_quarters_give_way_to_months_for_the_latest_year() -> None:
    periods = notes_periods(date(2026, 12, 20))
    assert periods[0] == "2015q1" and "2025q3" in periods and "2025q4" not in periods
    # December 2025 is among the latest twelve months, so its quarter's months stay monthly.
    assert periods[periods.index("2025q3") + 1 :][:3] == ["2025_10", "2025_11", "2025_12"]
    assert periods[-1] == "2026_11" and len(periods) == 43 + 14
    # Once December 2026 is published, the fourth quarter of 2025 is one archive.
    later = notes_periods(date(2027, 1, 20))
    assert "2025q4" in later and "2025_12" not in later and later[-1] == "2026_12"
