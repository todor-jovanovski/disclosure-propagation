"""Recognition through Masking, and the readings' agreement under a reworded prompt."""

import pytest

from disprop.reidentification import SAMPLED_IN, Guess, recognizes, sampled
from disprop.stability import Agreement, match, perturbed, repeated
from disprop.statements import STATEMENT_TASK, ShockStatement

NAMES = ("ford motor", "ford motor credit")


@pytest.mark.parametrize(
    ("company", "ticker", "expected"),
    [
        ("Ford Motor Company", "", True),
        # The leading words of a name are the name in common use.
        ("Ford", "", True),
        ("", "f", True),
        ("General Motors", "GM", False),
        # Nothing said is nothing recognized.
        ("", "", False),
        ("Fordham", "", False),
    ],
)
def test_a_guess_counts_by_any_name_or_ticker(company: str, ticker: str, expected: bool) -> None:
    guess = Guess(clue="", company=company, ticker=ticker)
    assert recognizes(guess, NAMES, ("F",)) is expected


def test_the_sample_is_a_fixed_tenth() -> None:
    accessions = [f"0000000001-22-{number:06d}" for number in range(20_000)]
    drawn = [accession for accession in accessions if sampled(accession)]
    assert len(drawn) == pytest.approx(len(accessions) / SAMPLED_IN, rel=0.06)
    assert drawn == [accession for accession in accessions if sampled(accession)]


def _statement(quote: str, channel: str = "demand", **fields: str) -> ShockStatement:
    values = {
        "quote": quote, "channel": channel, "subject": "orders", "quantity_direction": "down",
        "tone": "negative", "scope": "firm_specific", "timing": "realized", "magnitude": "minor",
        "stated_change": "", "control_subtype": "not_applicable", "counterparties": [], **fields,
    }  # fmt: skip
    return ShockStatement.model_validate(values)


def test_agreement_pairs_the_same_claims() -> None:
    both = "Orders fell 5% while component costs rose sharply in the quarter"
    first = [_statement(both), _statement(both, "input_cost"), _statement("We hired a new CFO")]
    second = [
        _statement(both, "input_cost"),
        _statement("Orders fell 5% while component costs rose", scope="market_wide"),
    ]
    assert [(one.channel, other.channel) for one, other in match(first, second)] == [
        ("demand", "demand"),
        ("input_cost", "input_cost"),
    ]
    agreement = Agreement()
    agreement.add(first, second)
    assert agreement.overlap == pytest.approx(2 * 2 / 5)
    fields = agreement.fields()
    assert fields["channel"] == 1.0 and fields["scope"] == 0.5
    assert Agreement().overlap == 1.0 and Agreement().fields() == {}


def test_the_other_readings_are_cached_apart() -> None:
    again, reworded = repeated(STATEMENT_TASK), perturbed(STATEMENT_TASK)
    assert again.system == STATEMENT_TASK.system
    assert reworded.system != again.system and reworded.system.endswith(again.system)
    assert len({STATEMENT_TASK.version, again.version, reworded.version}) == 3
    assert again.output is reworded.output is STATEMENT_TASK.output
