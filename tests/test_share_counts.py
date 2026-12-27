from datetime import UTC, date, datetime, timedelta

import polars as pl
import pytest

from disprop.share_counts import Market, at_scale, reported_counts, share_history

# Price per share, usual dollar volume, and the sessions it is usual over.
YUM = Market(90.0, 240e6, 250)
TEMPUS = Market(45.0, 140e6, 40)


def test_a_count_a_power_of_a_thousand_from_the_last_one_is_taken_at_its_scale() -> None:
    gallagher = Market(94.0, 99e6, 250)
    assert at_scale([([408e6], YUM), ([408e9], YUM), ([352e6], YUM)]) == [408e6, 408e6, 352e6]
    assert at_scale([([188e6], gallagher), ([189.6e12], gallagher)]) == pytest.approx(
        [188e6, 189.6e6]
    )
    # In thousands, as Clear Channel Outdoor's of May 2016.
    outdoor = Market(5.7, 0.64e6, 250)
    assert at_scale([([359.5e6], outdoor), ([359_915.0], outdoor)]) == [359.5e6, 359_915e3]
    # Where the last one was the error, the trading says so.
    assert at_scale([([50e9], Market(1.0, 0.4e6, 250)), ([51e6], Market(1.0, 0.4e6, 250))]) == [
        50e6,
        51e6,
    ]


def test_a_count_no_company_has_is_rescaled_or_left_out() -> None:
    # BioNTech's first, and Tempus AI's, which are all in thousands.
    assert at_scale([([226.8e9], Market(52.3, 60e6, 120))]) == pytest.approx([226.8e6])
    assert at_scale([([63_032.0], TEMPUS), ([165_612.0], TEMPUS)]) == [63_032e3, 165_612e3]
    # Planet Fitness's hundred shares of before its listing, and Chewy's beside a true average.
    assert at_scale([([100.0], YUM), ([100.0, 398e6], YUM)]) == [None, 398e6]


def test_neither_growth_nor_a_frenzy_is_an_error() -> None:
    # A merger that multiplies the shares by fifteen, and a small company in the news for a year.
    calm, frenzy = Market(10.0, 3e6, 250), Market(2.0, 90e6, 250)
    assert at_scale([([20e6], calm), ([300e6], calm)]) == [20e6, 300e6]
    assert at_scale([([20e6], calm), ([21e6], frenzy)]) == [20e6, 21e6]
    # A new listing's first session, on which half of the company changes hands.
    assert at_scale([([15e6], Market(18.5, 100e6, 1))]) == [15e6]
    # Grupo Simec's depositary shares, a few hundred a day of a company worth billions.
    assert at_scale([([165.8e6], Market(26.0, 7e3, 250))]) == [165.8e6]


def test_without_trades_the_last_count_tells() -> None:
    assert at_scale([([20e6], None), ([20.5e9], None), ([21e6], None)]) == pytest.approx(
        [20e6, 20.5e6, 21e6]
    )


def test_a_filing_is_judged_by_the_first_session_it_is_used_for() -> None:
    start = date(2020, 1, 1)
    days = [start + timedelta(days=offset) for offset in range(60)]
    sizes = pl.DataFrame(
        {
            "cik": [1] * 60 + [2] * 60,
            "session": days * 2,
            "price_per_share": [90.0] * 120,
            "dollar_volume": [240e6] * 60 + [1e6] * 60,
        }
    )

    def accepted(offset: int) -> datetime:
        return datetime.combine(start + timedelta(days=offset), datetime.min.time(), UTC) + (
            timedelta(hours=21)
        )

    entity, average = (
        "EntityCommonStockSharesOutstanding", "WeightedAverageNumberOfSharesOutstandingBasic"
    )  # fmt: skip
    facts = pl.DataFrame(
        [
            (1, entity, 408e6, days[9], "a"),
            (1, entity, 408e9, days[29], "b"),
            # A shell's count on the cover page and in the filing's older column; its true average.
            (2, entity, 100.0, days[9], "c"),
            (2, entity, 100.0, days[29], "d"),
            (2, average, 3e6, days[20], "d"),
            (2, average, 5e6, days[29], "d"),
        ],
        schema=["cik", "concept", "value", "period_end", "accession"],
        orient="row",
    ).with_columns(pl.lit("shares").alias("unit"), pl.col("period_end").alias("filed"))
    filings = pl.DataFrame(
        {"accession": ["a", "b", "c", "d"], "accepted_at": [accepted(k) for k in (10, 30, 10, 30)]},
        schema_overrides={"accepted_at": pl.Datetime("us", "UTC")},
    )
    counts = reported_counts(facts, filings)
    assert counts.get_column("counts").to_list() == [[408e6], [408e9], [100.0], [100.0, 5e6]]
    assert share_history(counts, sizes).rows() == [
        (1, accepted(10), 408e6),
        (1, accepted(30), pytest.approx(408e6)),
        (2, accepted(30), 5e6),
    ]
