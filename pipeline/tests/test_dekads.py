"""Month-based dekads. ROADMAP 6.1.

The previous definition — day of year `(dekad - 1) * 10 + 1`, over 36 dekads —
covered days 1-360 and dropped the rest. These tests are the property that
definition failed: every day of every year is in exactly one dekad.
"""
from datetime import date, timedelta

import config as C
import pytest
from vegetation.ndvi_anomaly import dekad_bounds, dekad_of

DEKADS = range(1, C.DEKADS_PER_YEAR + 1)


@pytest.mark.parametrize("year", [2023, 2024, 2100])  # 2100 is not a leap year
def test_dekads_tile_the_year_with_no_gaps_or_overlaps(year):
    cursor = date(year, 1, 1)
    for d in DEKADS:
        start, end = dekad_bounds(year, d)
        assert start == cursor, f"gap or overlap before dekad {d}"
        assert end > start
        cursor = end
    assert cursor == date(year + 1, 1, 1)


@pytest.mark.parametrize("year", [2023, 2024])
def test_every_day_maps_back_to_the_dekad_that_contains_it(year):
    day = date(year, 1, 1)
    while day.year == year:
        start, end = dekad_bounds(year, dekad_of(day))
        assert start <= day < end, day
        day += timedelta(days=1)


def test_the_days_the_old_calendar_dropped_are_covered():
    assert dekad_of(date(2023, 12, 27)) == 36
    assert dekad_of(date(2023, 12, 31)) == 36
    assert dekad_of(date(2024, 12, 31)) == 36


def test_a_leap_day_does_not_shift_later_dekads():
    """Day-of-year dekads moved every date after February in a leap year."""
    assert dekad_bounds(2023, 7) == (date(2023, 3, 1), date(2023, 3, 11))
    assert dekad_bounds(2024, 7) == (date(2024, 3, 1), date(2024, 3, 11))
    assert dekad_of(date(2024, 2, 29)) == 6


@pytest.mark.parametrize(
    ("year", "dekad", "days"),
    [
        (2023, 6, 8),  # 21-28 February
        (2024, 6, 9),  # 21-29 February, leap
        (2023, 3, 11),  # 21-31 January
        (2023, 12, 10),  # 21-30 April
    ],
)
def test_the_third_dekad_runs_to_the_end_of_the_month(year, dekad, days):
    start, end = dekad_bounds(year, dekad)
    assert (end - start).days == days


@pytest.mark.parametrize("bad", [0, 37, -1])
def test_out_of_range_dekads_are_refused(bad):
    with pytest.raises(ValueError):
        dekad_bounds(2024, bad)
