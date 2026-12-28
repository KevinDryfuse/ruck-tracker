from datetime import date

import pytest

from app.goal import goal_status
from app.trail import TRACK_END, TRACK_START, build_trail, trail_ticks, x_at


def test_line_runs_from_start_to_end():
    assert x_at(0.0) == TRACK_START
    assert x_at(1.0) == TRACK_END
    assert x_at(0.5) == pytest.approx((TRACK_START + TRACK_END) / 2)


def test_position_stays_on_the_line():
    assert x_at(-1.0) == TRACK_START
    assert x_at(2.0) == TRACK_END


def test_ticks_for_1500_miles():
    ticks = trail_ticks(1500.0)

    assert len(ticks) == 16
    assert [t.label for t in ticks if t.label] == ["0", "500", "1,000", "1,500"]
    assert ticks[0].x == TRACK_START
    assert ticks[-1].x == TRACK_END


def test_ticks_end_on_a_target_that_is_not_a_round_hundred():
    ticks = trail_ticks(1250.0)

    assert ticks[-1].label == "1,250"
    assert ticks[-1].x == TRACK_END


def test_no_pace_marker_before_the_year_starts():
    status = goal_status(2027, 1500.0, 0.0, date(2026, 12, 28))

    assert build_trail(status).x_pace is None


def test_flag_flips_near_the_end():
    early = goal_status(2027, 1500.0, 300.0, date(2027, 6, 1))
    late = goal_status(2027, 1500.0, 1450.0, date(2027, 12, 20))

    assert build_trail(early).flip_flag is False
    assert build_trail(late).flip_flag is True
