import polars as pl
import pytest

from disprop.gold import evaluation as ev


def test_ratios_are_weighted_and_bounded_by_a_firm_bootstrap() -> None:
    frame = pl.DataFrame(
        {
            "cik": [1, 1, 2, 3, 4],
            "weight": [1.0, 1.0, 2.0, 1.0, 1.0],
            "hit": [1, 0, 1, 1, 0],
            "one": [1, 1, 1, 1, 1],
        }
    )
    result = ev.estimate(frame, ["hit", "one"], seed=1, replicates=500)
    assert result.value == pytest.approx(4 / 6)
    assert result.value is not None and result.low is not None and result.high is not None
    assert result.low <= result.value <= result.high
    assert (result.items, result.firms) == (5, 4)
    assert ev.estimate(frame.clear(), ["hit", "one"]).value is None


def test_precision_recall_and_f1_come_from_counts() -> None:
    frame = pl.DataFrame(
        {"cik": [1, 2], "weight": [1.0, 1.0], "tp": [3, 1], "fp": [1, 1], "fn": [0, 2]}
    )
    scores = ev.precision_recall_f1(frame)
    assert scores["precision"].value == pytest.approx(4 / 6)
    assert scores["recall"].value == pytest.approx(4 / 6)
    assert scores["f1"].value == pytest.approx(8 / 12)


def test_macro_f1_averages_the_classes_that_occur() -> None:
    frame = pl.DataFrame(
        {
            "cik": [1, 2],
            "weight": [1.0, 1.0],
            "tp_demand": [1, 1],
            "fp_demand": [0, 0],
            "fn_demand": [0, 0],
            "tp_supply": [0, 0],
            "fp_supply": [1, 0],
            "fn_supply": [0, 1],
            "tp_pricing": [0, 0],
            "fp_pricing": [0, 0],
            "fn_pricing": [0, 0],
        }
    )
    assert ev.macro_f1(frame, ["demand", "supply", "pricing"]).value == pytest.approx(0.5)


def test_weights_are_inverse_chances_of_being_drawn() -> None:
    units = pl.DataFrame(
        {
            "component": ["annual_reports", "six_k"],
            "accession": ["r", "k"],
            "stratum_population": [1000, 400],
            "stratum_sample": [10, 40],
        }
    )
    items = pl.DataFrame(
        {
            "component": ["annual_reports", "annual_reports", "six_k"],
            "accession": ["r", "r", "k"],
            "item_population": [1, 600, 50],
            "item_sample": [1, 60, 10],
        }
    )
    weights = ev.item_weights(items, units)["weight"].to_list()
    assert weights == pytest.approx([100.0, 1000.0, 50.0])


def test_reserve_items_stand_for_their_strata() -> None:
    units = pl.DataFrame(
        {
            "component": ["shock_cards"] * 2,
            "split": ["test", "test"],
            "stratum": ["six_k/holdout", "six_k/holdout"],
            "stratum_population": [4000, 4000],
        }
    )
    items = pl.DataFrame(
        {
            "item": ["a", "b", "c", "d"],
            "split": ["test"] * 4,
            "item_stratum": ["six_k/holdout"] * 4,
        }
    )
    assert ev.reserve_weights(items, units)["weight"].to_list() == [1000.0] * 4


def test_names_match_as_written_or_by_leading_words() -> None:
    assert ev.same_name("Ford", "Ford Motor Company")
    assert ev.same_name("Taiwan Semiconductor Manufacturing Co., Ltd.", "Taiwan Semiconductor")
    assert not ev.same_name("Ford", "Fordham Industries")
    assert not ev.same_name("General Motors", "General Electric")


def test_records_match_one_to_one_by_role_and_counterparty() -> None:
    gold = [
        {"counterparty": "Apple", "role": "customer"},
        {"counterparty": "Samsung", "role": "competitor"},
        {"counterparty": "Samsung", "role": "customer"},
    ]
    predicted = [
        {"counterparty": "Apple Inc.", "role": "customer"},
        {"counterparty": "Samsung Electronics", "role": "competitor"},
        {"counterparty": "Apple", "role": "customer"},
    ]
    assert ev.record_counts(gold, predicted) == {"tp": 2, "fp": 1, "fn": 1}


def test_card_entries_take_the_newest_novelty_of_their_statements() -> None:
    statements = [
        {"channel": "demand", "quantity_direction": "up", "scope": "firm_specific",
         "timing": "realized", "novelty": "reiterated"},
        {"channel": "demand", "quantity_direction": "up", "scope": "firm_specific",
         "timing": "realized", "novelty": "changed"},
        {"channel": "input_cost", "quantity_direction": "up", "scope": "market_wide",
         "timing": "forward_looking", "novelty": None},
    ]  # fmt: skip
    entries = ev.card_entries(statements)
    assert entries == {
        ("demand", "up", "firm_specific", "realized"): "changed",
        ("input_cost", "up", "market_wide", "forward_looking"): None,
    }
    gold = {("demand", "up", "firm_specific", "realized"): "changed"}
    counts = ev.card_counts(gold, entries, ["demand", "input_cost", "pricing"])
    assert (counts["tp"], counts["fp"], counts["fn"]) == (1, 1, 0)
    assert (counts["novelty_agree"], counts["novelty_judged"]) == (1, 1)
    assert (counts["tp_demand"], counts["fp_input_cost"], counts["fn_pricing"]) == (1, 1, 0)
