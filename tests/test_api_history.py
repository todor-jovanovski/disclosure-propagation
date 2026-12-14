from datetime import date

import polars as pl
import pytest

from disprop.api.history import adjusted_closes, holdings_values


def prices(rows: list[tuple[int, int, float, float | None]]) -> pl.DataFrame:
    return pl.DataFrame(
        [(cik, date(2024, 1, day), close, ret) for cik, day, close, ret in rows],
        schema={"cik": pl.Int64, "session": pl.Date, "close": pl.Float64, "ret": pl.Float64},
        orient="row",
    )


def test_closes_are_adjusted_to_the_latest_one_through_a_split() -> None:
    # A 2-for-1 split on the 4th: the close halves while the total return is +10%.
    frame = prices([(1, 2, 100.0, 0.01), (1, 3, 100.0, 0.0), (1, 4, 55.0, 0.10), (1, 5, 66.0, 0.2)])

    closes = adjusted_closes(frame).get_column("close").to_list()

    assert closes == pytest.approx([50.0, 50.0, 55.0, 66.0])


def test_a_series_starts_at_its_latest_unknown_return() -> None:
    frame = prices([(1, 2, 10.0, 0.0), (1, 3, 30.0, None), (1, 4, 33.0, 0.1), (2, 2, 5.0, None)])

    closes = adjusted_closes(frame)

    assert closes.rows() == [
        (1, date(2024, 1, 3), pytest.approx(30.0)),
        (1, date(2024, 1, 4), 33.0),
        (2, date(2024, 1, 2), 5.0),
    ]


def test_holdings_are_valued_where_every_one_has_a_close() -> None:
    closes = pl.DataFrame(
        {
            "cik": [1, 1, 2],
            "session": [date(2024, 1, 2), date(2024, 1, 3), date(2024, 1, 3)],
            "close": [10.0, 11.0, 4.0],
        }
    )

    values = holdings_values(closes, {1: 2, 2: 5})

    assert values.rows() == [(date(2024, 1, 3), 42.0)]
