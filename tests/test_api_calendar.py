from datetime import date

from disprop.api.calendar import estimate_release

QUARTERLY = [date(2021, 4, 27), date(2021, 7, 27), date(2021, 10, 26), date(2022, 1, 25)]


def test_the_next_release_falls_52_weeks_after_last_years() -> None:
    known = [*QUARTERLY, date(2022, 4, 26)]

    assert estimate_release(known, date(2022, 5, 10)) == date(2022, 7, 26)


def test_last_years_release_counts_however_long_ago_the_latest_was() -> None:
    known = [date(2025, 10, 30), date(2026, 1, 29), date(2026, 4, 30), date(2026, 7, 30)]
    known.append(date(2026, 11, 2))

    assert estimate_release(known, date(2026, 12, 12)) == date(2027, 1, 28)


def test_a_preliminary_release_does_not_count_as_the_next_quarter() -> None:
    known = [*QUARTERLY, date(2022, 4, 5), date(2022, 4, 26)]

    assert estimate_release(known, date(2022, 5, 10)) == date(2022, 7, 26)


def test_a_release_that_is_late_is_expected_any_day() -> None:
    known = [*QUARTERLY, date(2022, 4, 26)]

    assert estimate_release(known, date(2022, 7, 28)) == date(2022, 7, 28)


def test_a_short_history_moves_on_by_quarters() -> None:
    assert estimate_release([date(2022, 3, 1)], date(2022, 3, 10)) == date(2022, 5, 31)
    assert estimate_release([date(2022, 3, 1)], date(2022, 7, 1)) == date(2022, 8, 30)


def test_a_firm_that_stopped_reporting_has_no_estimate() -> None:
    assert estimate_release(QUARTERLY, date(2023, 6, 1)) is None
    assert estimate_release([], date(2023, 6, 1)) is None
