import pytest

from disprop.depositary import ordinary_shares_per_ads


@pytest.mark.parametrize(
    ("title", "ratio"),
    [
        ("American Depositary Shares, each representing five Ordinary Shares.", 5),
        ("American depositary shares, each ADS represents two Class B ordinary shares", 2),
        (
            "American depositary shares (one American depositaryshare representing two Class A "
            "ordinary shares, parvalue US$0.0001 per share)",
            2,
        ),
        ("American Depositary Shares Each Representing 40 Overseas Listed Shares", 40),
        ("American depositary shares, each representing 360 ordinary shares", 360),
        ("American Depositary Shares, each representing one-fourth of one share of common", 0.25),
        (
            "American depositary shares, two American depositary shares representing one Class A "
            "ordinary share, par value US$0.000125 per share",
            0.5,
        ),
        ("American Depositary Shares (each representing one B share)", 1),
        ("American depositary shares (each representingone common share, CHF 0.10)", 1),
        ("American Depositary Shares, each representing seven Class Aordinary shares", 7),
        ("American Depositary Shares, each of which represents one share", 1),
        (
            "American depositary shares, every two American depositary shares representing three "
            "Class A ordinary shares",
            1.5,
        ),
        ("American depositary shares, each six (6) ADSs representing one (1) Class A share", 1 / 6),
        ("American depositary shares, each ADS represents Seventy-two (72) Class A shares", 72),
        ("American Depositary Shares, eachrepresenting one Class A ordinary share", 1),
        ("American Depositary Shares, every two representing five Class A ordinary shares", 2.5),
        ("American Depositary Share representing 100 Series B Shares", 100),
        ("American Depositary Shares representing two ordinary sharesof the issuer", 2),
        ("American Depositary Shares representing Ordinary Shares", None),
        ("Common Stock, $0.00001 par value per share", None),
        (None, None),
    ],
)
def test_ordinary_shares_per_ads(title: str | None, ratio: float | None) -> None:
    assert ordinary_shares_per_ads(title) == ratio


def test_depositary_filings_state_their_ratio_in_sentences_with_shares() -> None:
    from disprop.depositary import depositary_ratio, ratio_statements

    assert ratio_statements(
        "each American Depositary Share representing one-third of one preference share"
    ) == [(1 / 3, False)]
    receipt_face = "(Each American Depositary Share represents four deposited Shares)"
    assert ratio_statements(receipt_face) == [(4.0, False)]
    assert ratio_statements("American Depositary Shares, each representing two (2) Class A shares")
    # Placeholders and counts of other things are not ratios.
    assert ratio_statements("each ADS representing a specified number of ordinary shares") == []
    assert ratio_statements("ADSs representing an integral number of Deposited Securities") == []
    # An announced change wins over the receipt's original ratio.
    receipt = (
        "(Each American Depositary Share represents 1,000 deposited preferred Shares) "
        "OVERSTAMP: Effective August 23, 2005, each American Depositary Share represents one "
        "deposited Share."
    )
    assert depositary_ratio([receipt]) == 1.0
    assert depositary_ratio(["Each ADS represents two (2) Shares.", "No ratio here."]) == 2.0
    assert depositary_ratio(["No ratio here."]) is None
