"""Positions for the trail drawing on the Trailhead page.

The drawing is a line from 0 miles to the goal. Each position is a percentage
of the drawing's width, so the line fits a phone and a desktop the same way.
"""

from __future__ import annotations

from dataclasses import dataclass

from app.goal import BEFORE, GoalStatus

# The line starts and ends a little inside the drawing.
TRACK_START = 3.0
TRACK_END = 97.0

# The flag flips to the left near the end, so it stays inside the drawing.
FLIP_FLAG_AFTER = 0.9


@dataclass(frozen=True)
class Tick:
    x: float
    major: bool
    label: str | None


@dataclass(frozen=True)
class Trail:
    x_start: float
    x_end: float
    x_here: float
    # None when there is no pace to show yet.
    x_pace: float | None
    flip_flag: bool
    ticks: list[Tick]


def x_at(fraction: float) -> float:
    """Turn a fraction of the goal into a position on the line."""
    fraction = min(max(fraction, 0.0), 1.0)
    return TRACK_START + (TRACK_END - TRACK_START) * fraction


def trail_ticks(target_miles: float, step: int = 100, label_every: int = 500) -> list[Tick]:
    """Put a tick each `step` miles. Label the start, the goal and each `label_every` miles."""
    marks = list(range(0, int(target_miles) + 1, step))
    if marks[-1] != target_miles:
        marks.append(target_miles)

    ticks = []
    for miles in marks:
        labelled = miles % label_every == 0 or miles == target_miles
        ticks.append(
            Tick(
                x=x_at(miles / target_miles),
                major=labelled,
                label=f"{miles:,.0f}" if labelled else None,
            )
        )
    return ticks


def build_trail(status: GoalStatus) -> Trail:
    return Trail(
        x_start=TRACK_START,
        x_end=TRACK_END,
        x_here=x_at(status.fraction_done),
        x_pace=None if status.phase == BEFORE else x_at(status.pace_fraction),
        flip_flag=status.fraction_done > FLIP_FLAG_AFTER,
        ticks=trail_ticks(status.target_miles),
    )
