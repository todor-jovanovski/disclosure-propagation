from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import polars as pl
import pytest

from disprop.config import Settings
from disprop.figures import CHECK_CONCEPTS, Fact
from disprop.pipeline import Context, guarded, selections
from disprop.raw import RawStore
from disprop.steps.disclosures import DISCLOSURES_SCHEMA
from disprop.steps.figures import REPORTED_FIGURES_SCHEMA
from disprop.steps.surprises import (
    SURPRISE_MEASURES,
    _surprise_measures,
    _surprise_reads,
)
from disprop.surprises import (
    EPS_CONCEPTS,
    REVENUE_CONCEPTS,
    Guided,
    ReleaseFigure,
    Split,
    guidance_changes,
    quarter_index,
    restated,
    surprise,
)
from disprop.tables import Tables

# Calendar quarters ending 2019-03-31 to 2022-06-30, and the release of 2022-09-30's quarter.
ENDS = [
    date(year, month, 30 if month in (6, 9) else 31)
    for year in (2019, 2020, 2021, 2022)
    for month in (3, 6, 9, 12)
][:14]
CURRENT_END = date(2022, 9, 30)
DAY = date(2022, 10, 27)
ACCEPTED = datetime(2022, 10, 27, 20, 5, tzinfo=UTC)
EPS = [0.50, 0.55, 0.60, 0.70, 0.52, 0.58, 0.66, 0.75, 0.60, 0.61, 0.71, 0.80, 0.62, 0.70]


def quarter_fact(
    end: date,
    value: float,
    *,
    concept: str = "EarningsPerShareDiluted",
    unit: str = "USD/shares",
    filed: date | None = None,
) -> Fact:
    return Fact(
        concept=concept,
        unit=unit,
        period_start=end - timedelta(days=90),
        period_end=end,
        value=value,
        accession=f"x-{end}-{concept}",
        filed=filed or end + timedelta(days=35),
    )


def release(value: float, *, end: date = CURRENT_END, item: str = "eps_diluted_gaap",
            accepted: datetime = ACCEPTED, period: str = "quarter", text: str = "",
            currency: str = "USD", accession: str = "now") -> ReleaseFigure:  # fmt: skip
    return ReleaseFigure(
        accession=accession,
        accepted=accepted,
        item=item,
        period=period,
        period_end=end,
        value=value,
        value_text=text or f"{value:.2f}",
        scale="units",
        currency=currency,
    )


def eps_history(values: list[float] = EPS) -> list[Fact]:
    return [quarter_fact(end, value) for end, value in zip(ENDS, values, strict=True)]


def expected_sue(current: float, values: list[float]) -> float:
    series = [*values, current]
    changes = [series[i] - series[i - 4] for i in range(len(series) - 9, len(series) - 1)]
    mean = sum(changes) / len(changes)
    deviation = (sum((c - mean) ** 2 for c in changes) / (len(changes) - 1)) ** 0.5
    return (current - series[-5]) / deviation


def test_the_concept_lists_are_the_checked_ones() -> None:
    assert set(EPS_CONCEPTS) == CHECK_CONCEPTS["eps_diluted_gaap"]
    assert set(REVENUE_CONCEPTS) == CHECK_CONCEPTS["revenue"]


def test_52_and_53_week_quarters_number_alike_every_year() -> None:
    apple = [date(2020, 9, 26), date(2021, 9, 25), date(2022, 9, 24), date(2023, 9, 30)]
    assert [quarter_index(end) - quarter_index(apple[0]) for end in apple] == [0, 12, 24, 36]
    retail = [date(2022, 1, 29), date(2023, 1, 28), date(2024, 2, 3)]
    assert [quarter_index(end) - quarter_index(retail[0]) for end in retail] == [0, 12, 24]
    assert quarter_index(date(2022, 12, 31)) - quarter_index(date(2022, 9, 30)) == 3


def test_sue_is_the_seasonal_change_over_its_dispersion_in_the_eight_quarters_before() -> None:
    result = surprise("eps_diluted_gaap", [release(0.85)], eps_history(), [], [], DAY)
    assert result.status == "computed" and result.changes == 8
    assert result.year_ago == pytest.approx(0.71) and result.year_ago_source == "xbrl"
    assert result.surprise == pytest.approx(expected_sue(0.85, EPS))


def test_the_latest_filing_of_a_quarter_known_before_the_release_counts() -> None:
    restatement = quarter_fact(ENDS[10], 0.41, filed=date(2022, 8, 1))
    result = surprise("eps_diluted_gaap", [release(0.85)], [*eps_history(), restatement], [], [],
                      DAY)  # fmt: skip
    assert result.year_ago == pytest.approx(0.41)


def test_per_share_history_is_restated_for_splits_after_it_was_filed() -> None:
    # A 4-for-1 split on 2022-08-01: every filing before it reported pre-split amounts, except
    # the second quarter of 2022, filed after it.
    values = [value * 4 for value in EPS[:-1]] + [EPS[-1]]
    facts = [
        quarter_fact(end, value, filed=date(2022, 8, 5) if end == ENDS[-1] else None)
        for end, value in zip(ENDS, values, strict=True)
    ]
    splits = [Split(date(2022, 8, 1), 4.0), Split(date(2022, 11, 1), 2.0)]
    result = surprise("eps_diluted_gaap", [release(0.85)], facts, [], splits, DAY)
    assert result.year_ago == pytest.approx(0.71)
    assert result.surprise == pytest.approx(expected_sue(0.85, EPS))
    assert restated(8.0, date(2022, 7, 1), DAY, splits) == 2.0


def test_untagged_fourth_quarters_come_from_their_release_then_from_the_year() -> None:
    fourth = {end for end in ENDS if end.month == 12}
    facts = [fact for fact in eps_history() if fact.period_end not in fourth]
    assert surprise("eps_diluted_gaap", [release(0.85)], facts, [], [], DAY).changes == 6
    # 2021's fourth quarter from its own release, 2020's from the year less nine months, and
    # 2019's from neither, which leaves seven changes.
    q4_2021 = release(0.80, end=date(2021, 12, 31), accepted=datetime(2022, 2, 1, tzinfo=UTC),
                      accession="q4-2021")  # fmt: skip
    year_2020 = Fact("EarningsPerShareDiluted", "USD/shares", date(2020, 1, 1), date(2020, 12, 31),
                     2.51, "k", date(2021, 2, 20))  # fmt: skip
    nine_2020 = Fact("EarningsPerShareDiluted", "USD/shares", date(2020, 1, 1), date(2020, 9, 30),
                     1.76, "q", date(2020, 11, 1))  # fmt: skip
    result = surprise("eps_diluted_gaap", [release(0.85)], [*facts, year_2020, nine_2020],
                      [q4_2021], [], DAY)  # fmt: skip
    assert result.changes == 7
    full = surprise("eps_diluted_gaap", [release(0.85)], eps_history(), [], [], DAY)
    assert result.surprise != full.surprise
    # A tagged quarter outranks its release, and a release outranks the year less nine months.
    tagged = surprise("eps_diluted_gaap", [release(0.85)], [*eps_history(), year_2020, nine_2020],
                      [q4_2021], [], DAY)  # fmt: skip
    assert tagged.surprise == pytest.approx(full.surprise)


@pytest.mark.parametrize(
    ("figures", "facts", "status"),
    [
        ([], eps_history(), "no_figure"),
        ([release(0.85, item="eps_adjusted")], eps_history(), "no_figure"),
        ([release(0.85), release(0.83)], eps_history(), "ambiguous_figure"),
        ([release(0.85)], eps_history()[:9], "no_year_ago"),
        ([release(0.85)], eps_history()[6:], "short_history"),
        ([release(0.85)], eps_history([0.5 + 0.1 * (n % 4) for n in range(14)]), "no_dispersion"),
    ],
)
def test_a_surprise_needs_one_quarterly_figure_a_year_ago_and_six_changes(
    figures: list[ReleaseFigure], facts: list[Fact], status: str
) -> None:
    result = surprise("eps_diluted_gaap", figures, facts, [], [], DAY)
    assert result.status == status and result.surprise is None


def test_the_latest_quarter_of_a_release_counts_and_other_periods_do_not() -> None:
    figures = [
        release(0.85),
        release(0.79, end=date(2022, 6, 30)),
        release(2.40, period="nine_months"),
    ]
    result = surprise("eps_diluted_gaap", figures, eps_history(), [], [], DAY)
    assert result.value == 0.85 and result.period_end == CURRENT_END


def test_a_quarter_stated_per_share_and_per_ads_is_read_in_the_history_s_currency() -> None:
    earlier = [
        release(value, end=end, accepted=ACCEPTED - timedelta(days=30 * (14 - n)),
                currency="TWD", accession=f"r{n}")
        for n, (end, value) in enumerate(zip(ENDS, EPS, strict=True))
    ]  # fmt: skip
    figures = [release(0.85, currency="TWD"), release(0.14, currency="USD")]
    result = surprise("eps_diluted_gaap", figures, [], earlier, [], DAY)
    assert result.status == "computed" and result.value == 0.85


def revenue_history(concept: str, scale: float = 1.0, ends: list[date] = ENDS) -> list[Fact]:
    return [
        quarter_fact(end, (100 + 3 * n + (n % 4) * 5) * 1e6 * scale, concept=concept, unit="USD")
        for n, end in enumerate(ends)
    ]


def test_revenue_comes_from_the_concept_that_matched_an_earlier_release() -> None:
    # Gross revenue is tagged as Revenues, the release's revenue as contract revenue, a part of it.
    gross = revenue_history("Revenues", 1.2)
    contract = revenue_history("RevenueFromContractWithCustomerExcludingAssessedTax")
    current = release(141e6, item="revenue", text="141.0")
    without = surprise("revenue", [current], [*gross, *contract], [], [], DAY)
    assert without.concept == "Revenues"
    earlier = release(
        contract[-1].value,
        end=ENDS[-1],
        item="revenue",
        accepted=datetime(2022, 7, 28, tzinfo=UTC),
        text="144",
        accession="q2",
    )
    calibrated = surprise("revenue", [current], [*gross, *contract], [earlier], [], DAY)
    assert calibrated.concept == "RevenueFromContractWithCustomerExcludingAssessedTax"
    assert calibrated.year_ago == contract[10].value


def test_concepts_that_agree_where_both_report_bridge_a_change_of_concept() -> None:
    old = revenue_history("SalesRevenueNet")[:8]
    new = revenue_history("RevenueFromContractWithCustomerExcludingAssessedTax")[6:]
    current = release(141e6, item="revenue", text="141.0")
    assert surprise("revenue", [current], [*old, *new], [], [], DAY).changes == 8
    differing = [quarter_fact(f.period_end, f.value * 1.1, concept=f.concept, unit="USD")
                 for f in old]  # fmt: skip
    assert surprise("revenue", [current], [*differing, *new], [], [], DAY).changes < 6


def test_a_foreign_issuer_without_quarterly_facts_takes_its_history_from_its_releases() -> None:
    earlier = [
        release(value, end=end, accepted=ACCEPTED - timedelta(days=30 * (14 - n)),
                currency="TWD", accession=f"r{n}")
        for n, (end, value) in enumerate(zip(ENDS, EPS, strict=True))
    ]  # fmt: skip
    current = release(0.85, currency="TWD")
    result = surprise("eps_diluted_gaap", [current], [], earlier, [], DAY)
    assert result.year_ago_source == "release"
    assert result.surprise == pytest.approx(expected_sue(0.85, EPS))
    assert surprise("eps_diluted_gaap", [release(0.85)], [], earlier, [], DAY).status == (
        "no_year_ago"
    )


def guided(low: float | None, high: float | None = None, *, accession: str = "now",
           accepted: datetime = ACCEPTED, item: str = "revenue", period: str = "full_year",
           year: str = "2022", status: str = "given", label: str = "Revenue",
           currency: str = "USD") -> Guided:  # fmt: skip
    return Guided(
        accession=accession,
        accepted=accepted,
        item=item,
        label=label,
        horizon_period=period,
        fiscal_year=year,
        status=status,
        low=low,
        high=low if high is None and low is not None else high,
        currency=currency,
        percent=False,
    )


def at(month: int) -> datetime:
    return datetime(2022, month, 1, tzinfo=UTC)


def test_guidance_change_is_the_midpoint_move_against_the_latest_earlier_guidance() -> None:
    earlier = [
        guided(90, 100, accession="jan", accepted=at(1)),
        guided(100, 110, accession="apr", accepted=at(4)),
        guided(1.0, accession="apr", accepted=at(4), item="eps_adjusted", label="Adjusted EPS"),
    ]
    own = [
        guided(110, 120, label="Net sales"),
        guided(5, 6, period="quarter_4"),
        guided(None, status="withdrawn", item="eps_adjusted", label="Adjusted EPS"),
        guided(50, period="other"),
        guided(40, item="other", label="Services revenue", year=""),
    ]
    results = {(r.guided.item, r.guided.horizon_period): r for r in guidance_changes(own, earlier)}
    full_year = results[("revenue", "full_year")]
    assert full_year.match == "matched" and full_year.prior is not None
    assert full_year.prior.accession == "apr" and full_year.change == pytest.approx(10 / 105)
    assert results[("revenue", "quarter_4")].match == "initiated"
    assert results[("eps_adjusted", "full_year")].match == "withdrawn"
    assert results[("revenue", "other")].match == "unkeyed"
    assert results[("other", "full_year")].match == "unkeyed"


def test_guidance_after_a_withdrawal_is_initiated_and_ambiguous_guidance_is_not_compared() -> None:
    withdrawn = [guided(None, status="withdrawn", accession="apr", accepted=at(4))]
    assert [r.match for r in guidance_changes([guided(100)], withdrawn)] == ["initiated"]
    twice = [guided(100, accession="apr", accepted=at(4)), guided(101, accession="apr",
                                                                   accepted=at(4))]  # fmt: skip
    assert [r.match for r in guidance_changes([guided(100)], twice)] == ["incomparable"]
    assert [r.match for r in guidance_changes(twice, [])] == ["ambiguous", "ambiguous"]
    repeated = [guided(100), guided(100)]
    assert [r.match for r in guidance_changes(repeated, [])] == ["initiated"]
    other_currency = [guided(100, accession="apr", accepted=at(4), currency="EUR")]
    assert [r.match for r in guidance_changes([guided(100)], other_currency)] == ["incomparable"]
    zero = [guided(0, accession="apr", accepted=at(4))]
    assert [r.match for r in guidance_changes([guided(100)], zero)] == ["incomparable"]
    labels = [guided(10, item="other", label="Adjusted  EBITDA", accession="apr", accepted=at(4))]
    other = guidance_changes([guided(11, item="other", label="adjusted EBITDA")], labels)
    assert [r.match for r in other] == ["matched"]


def write(context: Context, dataset: str, partition: str, rows: list[dict[str, object]],
          schema: dict[str, pl.DataType]) -> None:  # fmt: skip
    context.tables.write(dataset, partition, pl.DataFrame(rows, schema=schema), "x")


def test_the_step_reads_only_what_was_known_before_the_disclosure(tmp_path: Path) -> None:
    context = Context(
        settings=Settings(data_dir=tmp_path, sec_user_agent=""),
        tables=Tables(tmp_path / "tables"),
        raw=RawStore(tmp_path / "raw"),
    )
    disclosures = [
        {"cik": 1, "accession": accession, "form": "8-K", "accepted_at": moment,
         "event_class": "earnings", "needs_classification": False, "items": ["2.02"]}
        for accession, moment in (("q2", datetime(2022, 7, 28, 20, tzinfo=UTC)), ("q3", ACCEPTED))
    ]  # fmt: skip
    write(context, "disclosures", "development", disclosures, DISCLOSURES_SCHEMA)
    figure = {"cik": 1, "item": "eps_diluted_gaap", "period": "quarter", "value_text": "",
              "scale": "units", "currency": "USD", "quote": "q", "quote_verified": True,
              "value_found": True}  # fmt: skip
    write(context, "reported_figures", "q2", [{**figure, "accession": "q2",
          "accepted_at": disclosures[0]["accepted_at"], "period_end": ENDS[-1],
          "value": 0.70, "value_text": "0.70"}], REPORTED_FIGURES_SCHEMA)  # fmt: skip
    write(context, "reported_figures", "q3", [{**figure, "accession": "q3",
          "accepted_at": ACCEPTED, "period_end": CURRENT_END, "value": 0.85,
          "value_text": "0.85"}], REPORTED_FIGURES_SCHEMA)  # fmt: skip
    # A 2-for-1 split on 1 August: the second quarter of 2022, filed after it, reports half the
    # pre-split amount. The year-ago quarter is restated on the release's own day, not yet known.
    facts = [
        *eps_history([*EPS[:-1], EPS[-1] / 2]),
        quarter_fact(ENDS[10], 0.10, filed=DAY),
    ]
    context.tables.write(
        "xbrl_facts",
        "all",
        pl.DataFrame(
            [
                {
                    "cik": 1,
                    "taxonomy": "us-gaap",
                    "concept": f.concept,
                    "unit": f.unit,
                    "period_start": f.period_start,
                    "period_end": f.period_end,
                    "value": f.value,
                    "accession": f.accession,
                    "fiscal_year": None,
                    "fiscal_period": None,
                    "form": "10-Q",
                    "filed": f.filed,
                    "frame": None,
                }
                for f in facts
            ]
        ).cast({"fiscal_year": pl.Int32, "fiscal_period": pl.String, "frame": pl.String}),
        "x",
    )
    sessions = [date(2022, 7, 29), date(2022, 8, 1), date(2022, 10, 27), date(2022, 10, 28)]
    context.tables.write(
        "universe",
        "all",
        pl.DataFrame({"session": sessions, "cik": [1] * 4, "security": ["s"] * 4}),
        "x",
    )
    context.tables.write(
        "daily_returns",
        "all",
        pl.DataFrame(
            {"security": ["s"] * 4, "session": sessions, "split_factor": [1.0, 2.0, 1.0, 3.0]}
        ),
        "x",
    )
    declared = _surprise_reads(context, "q3")
    with guarded(context, SURPRISE_MEASURES, declared):
        result = _surprise_measures(context, "q3")

    assert declared["reported_figures"] == ["q2", "q3"]
    facts_read = selections(declared["xbrl_facts"])
    assert facts_read is not None and facts_read[0].at == DAY - timedelta(days=1)
    sue = result.filter(pl.col("measure") == "sue").row(0, named=True)
    # The split of 1 August halves every quarter filed before it; the one of 28 October comes
    # after the release.
    assert sue["status"] == "computed" and sue["year_ago"] == pytest.approx(0.71 / 2)
    halved = [value / 2 for value in EPS]
    assert sue["surprise"] == pytest.approx(expected_sue(0.85, halved))
    revenue = result.filter(pl.col("measure") == "revenue_surprise").row(0, named=True)
    assert revenue["status"] == "no_figure"
