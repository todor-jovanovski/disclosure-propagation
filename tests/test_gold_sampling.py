from datetime import date

import polars as pl

from disprop.gold.sampling import (
    DEVELOPMENT,
    allocate,
    blind_keys,
    era,
    era_expr,
    split_of,
    stratified,
    systematic,
    uniform,
)
from disprop.sectors import sector


def test_random_numbers_depend_only_on_seed_purpose_and_key() -> None:
    assert uniform(1, "split", 320193) == uniform(1, "split", 320193)
    assert uniform(1, "split", 320193) != uniform(2, "split", 320193)
    assert uniform(1, "split", 320193) != uniform(1, "blind", 320193)
    assert 0 <= uniform(1, "split", 320193) < 1


def test_eras_run_to_the_holdout_which_starts_in_november_2024() -> None:
    assert era(date(2015, 3, 2)) == "2015-2019"
    assert era(date(2020, 1, 1)) == "2020-2022"
    assert era(date(2024, 10, 31)) == "2023-cutoff"
    assert era(date(2024, 11, 1)) == "holdout"
    days = pl.DataFrame({"day": [date(2019, 12, 31), date(2023, 1, 1), date(2026, 12, 1)]})
    assert days.select(era_expr("day")).to_series().to_list() == [
        "2015-2019",
        "2023-cutoff",
        "holdout",
    ]


def test_about_thirty_percent_of_firms_go_to_development() -> None:
    splits = [split_of(cik) for cik in range(10_000)]
    assert 0.28 < splits.count(DEVELOPMENT) / len(splits) < 0.32


def test_sectors_are_fama_french_12_industries_of_the_sic_code() -> None:
    assert sector("3674") == "BusEq"  # semiconductors
    assert sector("3711") == "Durbl"  # motor vehicles
    assert sector("2834") == "Hlth"  # pharmaceuticals
    assert sector("6022") == "Money"  # state banks
    assert sector("4911") == "Utils"
    assert sector("1311") == "Enrgy"
    assert sector("4512") == "Other"  # airlines: in no range
    assert sector(None) == "Unknown"


def test_allocation_is_proportional_with_a_minimum() -> None:
    assert allocate(9, {"domestic": 85, "foreign": 15}, minimum=1) == {"domestic": 7, "foreign": 2}
    assert allocate(4, {"domestic": 99, "foreign": 1}, minimum=1) == {"domestic": 3, "foreign": 1}
    assert allocate(15, {"a": 1.0, "b": 1.0, "c": 1.0, "d": 1.0}) == {
        "a": 4,
        "b": 4,
        "c": 4,
        "d": 3,
    }
    assert allocate(3, {"a": 1.0, "b": 0.0}) == {"a": 3, "b": 0}
    assert sum(allocate(100, {"x": 0.6, "y": 0.2, "z": 0.2}).values()) == 100


def test_systematic_sampling_spreads_over_the_sorted_frame() -> None:
    frame = pl.DataFrame({"key": [f"k{i}" for i in range(100)], "sector": ["a"] * 50 + ["b"] * 50})
    drawn = systematic(frame, 10, ["sector"], seed=7, purpose="test")
    assert drawn.height == 10
    assert drawn.get_column("sector").value_counts().sort("sector")["count"].to_list() == [5, 5]
    assert drawn.equals(systematic(frame, 10, ["sector"], seed=7, purpose="test"))
    assert systematic(frame, 200, ["sector"], seed=7, purpose="test").height == 100


def test_stratified_draws_record_each_stratums_size_and_sample() -> None:
    frame = pl.DataFrame(
        {
            "key": [f"k{i}" for i in range(30)],
            "era": ["early"] * 20 + ["late"] * 10,
            "sector": ["a", "b"] * 15,
        }
    )
    drawn = stratified(frame, {("early",): 4, ("late",): 2}, ["era"], ["sector"], 1, "t")
    summary = drawn.group_by("stratum").agg(
        pl.len(), pl.col("stratum_population").first(), pl.col("stratum_sample").first()
    )
    assert sorted(summary.rows()) == [("early", 4, 20, 4), ("late", 2, 10, 2)]


def test_a_fifth_of_items_is_blind() -> None:
    keys = [f"item{i}" for i in range(50)]
    blind = blind_keys(keys, seed=3, purpose="six_k/test")
    assert len(blind) == 10
    assert blind == blind_keys(list(reversed(keys)), seed=3, purpose="six_k/test")
