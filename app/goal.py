"""Maths for a yearly mileage goal.

This module has no database and no clock. Give it the numbers and a date.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

BEFORE = "before"
DURING = "during"
AFTER = "after"

# Treat totals this near the target as equal. Floats do not add up exactly.
_CLOSE_ENOUGH = 1e-9


@dataclass(frozen=True)
class GoalStatus:
    year: int
    target_miles: float
    miles_done: float
    today: date

    # "before", "during" or "after" the goal year.
    phase: str
    days_in_year: int
    # 0 before the year starts. The last day number after the year ends.
    day_of_year: int
    # Today counts as a day left while the year runs.
    days_left: int
    days_until_start: int

    miles_left: float
    # 0 to 1. Stops at 1 when the total passes the target.
    fraction_done: float
    reached: bool

    # The miles for each day at an even pace.
    even_pace_per_day: float
    # Where an even pace stands when today starts.
    pace_miles: float
    pace_fraction: float
    # Positive is ahead of an even pace. Negative is behind.
    ahead_by: float

    # None when no miles or no days are left.
    needed_per_day: float | None
    # None until there are miles in the goal year.
    average_per_day: float | None
    # The finish date at the average so far. None when there is no average.
    projected_finish: date | None

    @property
    def needed_per_week(self) -> float | None:
        if self.needed_per_day is None:
            return None
        return self.needed_per_day * 7


def goal_status(year: int, target_miles: float, miles_done: float, today: date) -> GoalStatus:
    """Work out where the goal stands on the given day."""
    if target_miles <= 0:
        raise ValueError("target_miles must be more than zero")

    start = date(year, 1, 1)
    end = date(year, 12, 31)
    days_in_year = (end - start).days + 1

    if today < start:
        phase = BEFORE
        day_of_year = 0
        full_days_done = 0
    elif today > end:
        phase = AFTER
        day_of_year = days_in_year
        full_days_done = days_in_year
    else:
        phase = DURING
        day_of_year = (today - start).days + 1
        # Today is not finished. Only the days before it are done.
        full_days_done = day_of_year - 1

    days_left = days_in_year - full_days_done
    days_until_start = max((start - today).days, 0)

    miles_done = max(miles_done, 0.0)
    reached = miles_done >= target_miles - _CLOSE_ENOUGH
    miles_left = 0.0 if reached else target_miles - miles_done

    even_pace_per_day = target_miles / days_in_year
    pace_miles = even_pace_per_day * full_days_done
    ahead_by = miles_done - pace_miles

    needed_per_day = None
    if not reached and days_left > 0:
        needed_per_day = miles_left / days_left

    average_per_day = None
    projected_finish = None
    if phase == DURING and miles_done > 0:
        average_per_day = miles_done / day_of_year
        if not reached:
            days_to_go = math.ceil(miles_left / average_per_day)
            projected_finish = today + timedelta(days=days_to_go)

    return GoalStatus(
        year=year,
        target_miles=target_miles,
        miles_done=miles_done,
        today=today,
        phase=phase,
        days_in_year=days_in_year,
        day_of_year=day_of_year,
        days_left=days_left,
        days_until_start=days_until_start,
        miles_left=miles_left,
        fraction_done=min(miles_done / target_miles, 1.0),
        reached=reached,
        even_pace_per_day=even_pace_per_day,
        pace_miles=pace_miles,
        pace_fraction=min(pace_miles / target_miles, 1.0),
        ahead_by=ahead_by,
        needed_per_day=needed_per_day,
        average_per_day=average_per_day,
        projected_finish=projected_finish,
    )
