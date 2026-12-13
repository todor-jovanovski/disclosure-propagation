from datetime import date

import pytest

from disprop.documents import Block
from disprop.figures import (
    FIGURES_TASK,
    Fact,
    FigureToCheck,
    check_figure,
    excerpt,
    parse_number,
    scaled,
    tolerance,
    value_in_quote,
)

EIGHT_K = [
    Block("FORM 8-K"),
    Block("Check the appropriate box below if the Form 8-K filing is intended to satisfy"),
    Block("Item 2.02Results of Operations and Financial Condition."),
    Block("On October 27, 2022, the Company issued a press release."),
]
RELEASE = [
    Block("Company Reports Fourth Quarter Results"),
    Block("Revenue of $90.1 billion, up 8 percent."),
    *[Block(f"Filler paragraph {n} about our people and culture." * 6) for n in range(30)],
    Block("For the first quarter of fiscal 2023, the Company expects revenue of $6.0 billion."),
    Block("CONDENSED CONSOLIDATED STATEMENTS OF OPERATIONS"),
    Block("Three Months Ended | Twelve Months Ended", table=True),
    Block("Total net sales | 90,146 | 83,360 | 394,328 | 365,817", table=True),
    Block("Diluted | $ | 1.29 | $ | 1.24 | $ | 6.11 | $ | 5.61", table=True),
    Block("CONDENSED CONSOLIDATED BALANCE SHEETS"),
    Block("Cash and cash equivalents | 23,646 | 34,940", table=True),
    Block("Deferred revenue | 7,912 | 7,612", table=True),
]


def test_the_excerpt_keeps_openings_guidance_and_figure_tables() -> None:
    text = excerpt([("8-K", EIGHT_K), ("EX-99.1", RELEASE)])
    assert text.startswith("[8-K]\nItem 2.02Results of Operations")
    assert "Check the appropriate box" not in text
    assert "[EX-99.1]\nCompany Reports Fourth Quarter Results" in text
    assert "expects revenue of $6.0 billion" in text
    assert "CONDENSED CONSOLIDATED STATEMENTS OF OPERATIONS\nThree Months Ended" in text
    assert "Diluted | $ | 1.29" in text
    # A balance sheet reports neither earnings per share nor revenue.
    assert "Cash and cash equivalents" not in text
    assert "Deferred revenue" not in text
    # Paragraphs beyond the opening that neither guide nor report figures stay out.
    assert "Filler paragraph 29" not in text


def test_a_6k_starts_after_its_cover_page() -> None:
    six_k = [
        Block("FORM 6-K"),
        Block("For the month of September 2022"),
        Block("Indicate by check mark whether the registrant files annual reports under cover of"),
        Block("Form 20-F | x | Form 40-F |", table=True),
        Block("Indicate by check mark if the registrant is submitting the Form 6-K in paper"),
        Block("TSMC September 2022 Revenue Report"),
        Block("Revenue for September 2022 was approximately NT$208.25 billion."),
    ]
    assert excerpt([("6-K", six_k)]) == (
        "[6-K]\nTSMC September 2022 Revenue Report\n"
        "Revenue for September 2022 was approximately NT$208.25 billion."
    )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1.29", 1.29),
        ("(0.27)", -0.27),
        ("\u22120.27", -0.27),
        ("90,146", 90146.0),
        ("$6.70", 6.70),
        ("NT$5.30", 5.30),
        ("", None),
        ("n/a", None),
    ],
)
def test_numbers_are_read_as_filings_write_them(text: str, expected: float | None) -> None:
    assert parse_number(text) == expected


def test_values_scale_and_must_appear_in_their_quote() -> None:
    assert scaled("39.4", "billions") == pytest.approx(39.4e9)
    assert value_in_quote("1.29", "Diluted | $ | 1.29 | $ | 1.24")
    assert value_in_quote("(0.27)", "Net loss per share | (0.27) | 0.97")
    assert not value_in_quote("1.30", "Diluted | $ | 1.29 | $ | 1.24")
    assert tolerance("1.29", "units") == pytest.approx(0.005)
    assert tolerance("39.4", "billions") == pytest.approx(0.05e9)
    assert tolerance("90,146", "millions") == pytest.approx(0.5e6)


def fact(
    value: float,
    *,
    concept: str = "EarningsPerShareDiluted",
    unit: str = "USD/shares",
    start: date = date(2022, 6, 26),
    end: date = date(2022, 9, 24),
    filed: date = date(2022, 10, 28),
    accession: str = "10-Q",
) -> Fact:
    return Fact(concept, unit, start, end, value, accession, filed)


def figure(
    value_text: str = "1.29",
    *,
    item: str = "eps_diluted_gaap",
    period: str = "quarter",
    end: date | None = date(2022, 9, 24),
    scale: str = "units",
) -> FigureToCheck:
    return FigureToCheck(
        item=item,
        period=period,
        period_end=end,
        value=scaled(value_text, scale),
        value_text=value_text,
        scale=scale,
        currency="USD",
        accepted=date(2022, 10, 27),
    )


def test_eps_matches_the_first_report_of_its_period_to_the_cent() -> None:
    assert check_figure(figure("1.29"), [fact(1.29)]).status == "matched"
    assert check_figure(figure("1.29"), [fact(1.24)]).status == "mismatched"
    # A later restatement does not rescue a misread figure, and older facts do not count.
    restated = [fact(1.20), fact(1.29, filed=date(2023, 10, 30), accession="restated")]
    assert check_figure(figure("1.29"), restated).xbrl_accession == "10-Q"
    earlier = [fact(1.29, filed=date(2022, 1, 1))]
    assert check_figure(figure("1.29"), earlier).status == "no_fact"


def test_revenue_matches_within_the_precision_written() -> None:
    revenue = [
        fact(39_392e6, concept="Revenues", unit="USD"),
        fact(37_194e6, concept="RevenueFromContractWithCustomerExcludingAssessedTax", unit="USD"),
    ]
    check = check_figure(figure("39.4", item="revenue", scale="billions"), revenue)
    assert (check.status, check.xbrl_concept) == ("matched", "Revenues")


def test_fourth_quarters_without_a_quarterly_fact_have_none_and_adjusted_eps_is_unchecked() -> None:
    annual = [fact(6.11, start=date(2021, 9, 26))]
    assert check_figure(figure("1.29"), annual).status == "no_fact"
    full_year = figure("6.11", period="full_year")
    assert check_figure(full_year, annual).status == "matched"
    assert check_figure(figure("1.29", item="eps_adjusted"), annual).status == "not_checkable"
    assert check_figure(figure("1.29", end=None), annual).status == "not_checkable"


def test_the_output_schema_is_strict_and_quotes_come_first() -> None:
    schema = FIGURES_TASK.output.model_json_schema()
    assert schema["additionalProperties"] is False
    assert schema["required"][:2] == ["kind_quote", "release_kind"]
    for name in ("Figure", "GuidanceItem"):
        definition = schema["$defs"][name]
        assert definition["additionalProperties"] is False
        assert definition["required"][0] == "quote"


def test_the_figures_task_places_guidance_in_the_fiscal_calendar() -> None:
    item = FIGURES_TASK.output.model_json_schema()["$defs"]["GuidanceItem"]
    required = item["required"]
    assert (
        required.index("horizon") < required.index("horizon_period") < required.index("fiscal_year")
    )
    assert "quarter_4" in item["properties"]["horizon_period"]["enum"]
