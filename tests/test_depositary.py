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
