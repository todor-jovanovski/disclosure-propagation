from datetime import UTC, datetime

import polars as pl

from disprop.steps.aliases import ticker_aliases


def test_a_ticker_still_listed_stays_valid_and_a_gone_one_ends_at_its_last_sighting() -> None:
    first, snapshot = datetime(2019, 1, 1, tzinfo=UTC), datetime(2026, 12, 5, tzinfo=UTC)
    gone = datetime(2022, 6, 1, tzinfo=UTC)
    listings = pl.DataFrame(
        {
            "cik": [1, 1],
            "symbol": ["FB", "META"],
            "first_seen": [first, gone],
            "last_seen": [gone, snapshot],
            "from_current": [False, True],
        }
    )
    aliases = {row["name"]: row for row in ticker_aliases(listings).iter_rows(named=True)}
    assert aliases["FB"]["valid_to"] == gone
    # Open-ended, so a filing accepted after the snapshot still masks and finds it.
    assert aliases["META"]["valid_to"] is None
    assert aliases["META"]["known_at"] == gone
