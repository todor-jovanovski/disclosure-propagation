from disprop.gold.forms import field_paths, form
from disprop.gold.guide import parse_guide, read_guide
from disprop.gold.labels import LABELS

GUIDE = """# Guide

## General rules

- Label only what the text states.

## Annual reports (`annual_reports`)

Each item is one passage.

### `relationships`

A record per counterparty.

#### `flow`

What flows.

### `unnamed_dependencies`

Unnamed ones.

## Link audit (`link_audit`)

### `entity`

The CIK.

## Notes (`note`)

Doubts.
"""


def test_rules_are_read_per_component_and_field() -> None:
    guide = parse_guide(GUIDE)
    assert guide.general == "- Label only what the text states."
    assert guide.introductions["annual_reports"] == "Each item is one passage."
    assert guide.rule("annual_reports", ("relationships",)) == "A record per counterparty."
    assert guide.rule("annual_reports", ("relationships", "flow")) == "What flows."
    # The audit falls back to the component whose fields it labels.
    assert guide.rule("link_audit", ("relationships", "flow")) == "What flows."
    assert guide.rule("link_audit", ("entity",)) == "The CIK."
    assert guide.rule("six_k", ("note",)) == "Doubts."


def test_every_field_of_every_label_has_a_rule_in_the_guide() -> None:
    guide = read_guide()
    missing = [
        f"{component}: {'.'.join(path)}"
        for component, model in LABELS.items()
        for path in field_paths(model)
        if not guide.rule(component, path)
    ]
    assert missing == []
    assert guide.general.startswith("- Label only what the text states")


def test_forms_describe_choices_lists_and_quotes() -> None:
    passage = form("annual_reports", read_guide())
    fields = {field["name"]: field for field in passage["fields"]}
    assert fields["relationships"]["kind"] == "list"
    entry = {field["name"]: field for field in fields["relationships"]["fields"]}
    assert entry["flow"]["kind"] == "choice"
    assert "ip_license" in entry["flow"]["values"]
    assert entry["quote"]["kind"] == "quote"
    assert entry["revenue_share"]["kind"] == "number"
    assert entry["revenue_share"]["optional"]
    six_k = {field["name"]: field for field in form("six_k", read_guide())["fields"]}
    assert six_k["releases_results_or_guidance"]["kind"] == "bool"
    assert six_k["releases_results_or_guidance"]["required"]
