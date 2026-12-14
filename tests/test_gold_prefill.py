from disprop.gold.labels import PassageLabel, ShockCardLabel, SixKLabel
from disprop.gold.prefill import card_proposal, class_proposal, passage_proposal


def test_a_passages_link_extraction_becomes_its_proposed_label() -> None:
    output = {
        "links": [
            {
                "passage": 4,
                "counterparty": "Apple",
                "role": "customer",
                "quote": "Apple accounted for 59% of our revenue.",
                "flow": "goods",
                "revenue_share": 59.0,
                "supplier_dependency": "significant_customer",
                "customer_dependency": "mentioned",
                "specificity": "unknown",
                "prominence": "not_applicable",
            }
        ],
        "unnamed_dependencies": [],
    }
    label = passage_proposal(output)
    assert "passage" not in label["relationships"][0]
    assert PassageLabel.model_validate(label).relationships[0].revenue_share == 59.0


def test_classifications_become_decisions_with_their_quotes() -> None:
    label = class_proposal("six_k", False, "a sentence the model quoted anyway")
    assert SixKLabel.model_validate(label).quote == ""
    assert class_proposal("officer_change", True, "John Smith resigned as CFO.") == {
        "officer_change": True,
        "quote": "John Smith resigned as CFO.",
        "note": "",
    }


def test_statements_become_one_entry_per_combination_without_novelty() -> None:
    statement = {
        "quote": "Demand for our chips rose sharply.",
        "channel": "demand",
        "quantity_direction": "up",
        "scope": "firm_specific",
        "timing": "realized",
        "control_subtype": "not_applicable",
    }
    statements = [statement, {**statement, "quote": "Orders doubled."}]
    label = card_proposal(statements, "scheduled_release", is_event=True)
    assert len(label["entries"]) == 1
    assert label["entries"][0]["quote"] == "Demand for our chips rose sharply."
    assert "novelty" not in label["entries"][0]
    assert card_proposal(statements, "update", is_event=False)["entries"] == []
    assert ShockCardLabel.model_validate(card_proposal([], None, is_event=False)).release_kind == (
        "not_applicable"
    )
