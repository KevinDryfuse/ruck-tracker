from datetime import date, timedelta

import pytest

from app.goal import AFTER, BEFORE, DURING, goal_status


def status(miles_done: float, today: date, year: int = 2027, target: float = 1500.0):
    return goal_status(year=year, target_miles=target, miles_done=miles_done, today=today)


def test_before_the_year_starts():
    s = status(0.0, date(2026, 12, 28))

    assert s.phase == BEFORE
    assert s.days_until_start == 4
    assert s.day_of_year == 0
    assert s.days_left == 365
    assert s.miles_left == 1500.0
    assert s.pace_miles == 0.0
    assert s.ahead_by == 0.0
    assert s.needed_per_day == pytest.approx(1500 / 365)
    assert s.projected_finish is None


def test_first_morning_is_on_pace_with_no_miles():
    s = status(0.0, date(2027, 1, 1))

    assert s.phase == DURING
    assert s.day_of_year == 1
    assert s.days_left == 365
    assert s.pace_miles == 0.0
    assert s.ahead_by == 0.0


def test_first_ruck_puts_the_day_ahead():
    s = status(5.0, date(2027, 1, 1))

    assert s.ahead_by == pytest.approx(5.0)
    assert s.needed_per_day == pytest.approx(1495 / 365)
    assert s.needed_per_week == pytest.approx(1495 / 365 * 7)


def test_middle_of_the_year():
    # 1 July is day 182. 181 full days are done and 184 are left.
    s = status(800.0, date(2027, 7, 1))

    assert s.day_of_year == 182
    assert s.days_left == 184
    assert s.pace_miles == pytest.approx(1500 * 181 / 365)
    assert s.ahead_by == pytest.approx(800 - 1500 * 181 / 365)
    assert s.needed_per_day == pytest.approx(700 / 184)
    assert s.fraction_done == pytest.approx(800 / 1500)


def test_behind_pace_is_negative():
    s = status(700.0, date(2027, 7, 1))

    assert s.ahead_by < 0


def test_last_day_still_counts():
    s = status(1496.0, date(2027, 12, 31))

    assert s.days_left == 1
    assert s.needed_per_day == pytest.approx(4.0)


def test_after_the_year_ends():
    s = status(1400.0, date(2028, 1, 5))

    assert s.phase == AFTER
    assert s.days_left == 0
    assert s.needed_per_day is None
    assert s.pace_miles == pytest.approx(1500.0)
    assert s.ahead_by == pytest.approx(-100.0)
    assert s.reached is False


def test_goal_reached():
    s = status(1500.2, date(2027, 11, 20))

    assert s.reached is True
    assert s.miles_left == 0.0
    assert s.fraction_done == 1.0
    assert s.needed_per_day is None
    assert s.projected_finish is None


def test_total_a_hair_under_the_target_counts_as_reached():
    s = status(1500.0 - 1e-12, date(2027, 12, 1))

    assert s.reached is True


def test_leap_year_has_366_days():
    s = status(0.0, date(2028, 1, 1), year=2028)

    assert s.days_in_year == 366
    assert s.even_pace_per_day == pytest.approx(1500 / 366)


def test_projected_finish_uses_the_average_so_far():
    # 50 miles in 10 days is 5 a day. 1,450 miles are left, so 290 more days.
    today = date(2027, 1, 10)
    s = status(50.0, today)

    assert s.average_per_day == pytest.approx(5.0)
    assert s.projected_finish == today + timedelta(days=290)


def test_target_must_be_more_than_zero():
    with pytest.raises(ValueError):
        status(0.0, date(2027, 1, 1), target=0.0)
