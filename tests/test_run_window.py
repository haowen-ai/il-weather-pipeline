from datetime import date, datetime, timezone

import pytest

from weather_pipeline.run_window import (
    BACKFILL,
    SCHEDULED,
    InvalidWindow,
    resolve_window,
    run_type_for,
)
from weather_pipeline.tasks import Clock

NOW = Clock(as_of=datetime(2026, 11, 21, 15, 30, tzinfo=timezone.utc))


def test_no_parameters_is_a_scheduled_run_over_the_last_14_days():
    assert resolve_window({}, NOW, 14) == (
        SCHEDULED,
        date(2026, 11, 7),
        date(2026, 11, 21),
    )
    assert resolve_window(None, NOW, 14)[0] == SCHEDULED


def test_empty_start_date_counts_as_no_parameter():
    assert resolve_window({"start_date": None, "end_date": None}, NOW, 14)[0] == SCHEDULED


def test_start_date_makes_a_backfill_that_ends_today_by_default():
    assert resolve_window({"start_date": "2021-01-01"}, NOW, 14) == (
        BACKFILL,
        date(2021, 1, 1),
        date(2026, 11, 21),
    )


def test_backfill_uses_the_end_date_when_given():
    params = {"start_date": "2023-01-01", "end_date": "2023-12-31"}
    assert resolve_window(params, NOW, 14) == (
        BACKFILL,
        date(2023, 1, 1),
        date(2023, 12, 31),
    )


def test_today_is_taken_in_utc():
    # 23:30 in Chicago on the 20th is already the 21st in UTC.
    late_evening = Clock(as_of=datetime.fromisoformat("2026-11-20T23:30:00-06:00"))
    assert resolve_window({}, late_evening, 14)[2] == date(2026, 11, 21)


@pytest.mark.parametrize(
    "params",
    [
        {"end_date": "2023-12-31"},
        {"start_date": "2023-12-31", "end_date": "2023-01-01"},
        {"start_date": "2026-11-22"},
        {"start_date": "2023-01-01", "end_date": "2026-11-22"},
        {"start_date": "01/01/2023"},
    ],
)
def test_unusable_dates_are_rejected(params):
    with pytest.raises(InvalidWindow):
        resolve_window(params, NOW, 14)


def test_sample_mode_is_dated_by_the_sample_and_cut_to_its_coverage():
    sample = Clock(
        as_of=datetime(2026, 3, 10, 12, tzinfo=timezone.utc),
        available_start=date(2026, 3, 1),
        available_end=date(2026, 3, 10),
    )
    assert resolve_window({}, sample, 14) == (
        SCHEDULED,
        date(2026, 3, 1),
        date(2026, 3, 10),
    )
    assert resolve_window({"start_date": "2021-01-01"}, sample, 14) == (
        BACKFILL,
        date(2026, 3, 1),
        date(2026, 3, 10),
    )
    with pytest.raises(InvalidWindow):
        resolve_window({"start_date": "2021-01-01", "end_date": "2021-12-31"}, sample, 14)


def test_run_type_for():
    assert run_type_for(None) == SCHEDULED
    assert run_type_for({"start_date": None}) == SCHEDULED
    assert run_type_for({"start_date": "2021-01-01"}) == BACKFILL
