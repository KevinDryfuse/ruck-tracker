"""Numbers and positions for the charts on the tally page.

This module has no database and no clock. Give it the rucks and a date.

Each chart stretches to the width of the page. A position across is a percentage
of that width. A position down is in pixels.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from datetime import date, timedelta

from app.formatting import day_month, fmt_miles, short_date

# The plot of the two big charts, in pixels down from the top of the drawing.
PLOT_TOP = 22
PLOT_HEIGHT = 200
BASELINE = PLOT_TOP + PLOT_HEIGHT
# The month names sit under the baseline.
CHART_HEIGHT = BASELINE + 28

# A bar fills this share of its week. The rest is the gap to the next bar.
BAR_SHARE = 0.72
# A bar runs this far under the baseline. The plot cuts off its round bottom corners.
BAR_TAIL = 4

# The label of the newest total needs this much room on the left of its dot.
LABEL_LEFT_FROM = 30.0
# It has no room on the right of its dot after this.
LABEL_LEFT_AFTER = 82.0

# A day gets a darker square at each of these miles.
LEVEL_STARTS = (3.0, 6.0, 9.0)

# One square of a month drawing, and the step to the next square.
CELL = 8
CELL_STEP = 10
MONTH_WIDTH = CELL_STEP * 6 + CELL
MONTH_HEIGHT = CELL_STEP * 5 + CELL


@dataclass(frozen=True)
class Outing:
    """One ruck, with only the numbers the charts use."""

    ruck_id: int
    day: date
    miles: float
    climb_ft: float | None = None


@dataclass(frozen=True)
class Day:
    """The rucks of one day, added up."""

    day: date
    miles: float
    rucks: int
    # The longest ruck of the day. The calendar links to its page.
    ruck_id: int


@dataclass(frozen=True)
class Tick:
    y: float
    label: str


@dataclass(frozen=True)
class MonthMark:
    # Where the month starts.
    x: float
    # The middle of the month. The name sits here.
    label_x: float
    first_day: date


@dataclass(frozen=True)
class Stop:
    """One week of the miles line. The page shows its numbers on hover."""

    x: float
    width: float
    mark_x: float
    mark_y: float
    text: str


@dataclass(frozen=True)
class MonthRow:
    first_day: date
    rucks: int
    miles: float
    total: float
    # None for a year with no goal.
    pace: float | None
    ahead_by: float | None


@dataclass(frozen=True)
class Burn:
    """The miles so far, as a line that climbs through the year."""

    # The line is drawn in days across and miles down. These are the size of that drawing.
    days: int
    top: float
    line: str
    area: str
    ticks: list[Tick]

    total: float
    end_x: float
    end_y: float
    label_left: bool
    label_below: bool

    # Where the even pace ends on the right edge. None for a year with no goal.
    pace_y: float | None
    # The even pace on the newest day. None for a year with no goal.
    pace_now: float | None

    stops: list[Stop]
    rows: list[MonthRow]

    # The day the total reached the goal. None when it did not, and for a year with no goal.
    met_on: date | None = None


@dataclass(frozen=True)
class Week:
    first_day: date
    last_day: date
    rucks: int
    miles: float
    # False for a week that has not started.
    started: bool
    best: bool

    # The whole week, for the hover.
    slot_x: float
    slot_width: float
    # The bar. `y` counts down from the top of the plot.
    x: float
    width: float
    y: float
    height: float
    text: str

    @property
    def middle(self) -> float:
        return self.slot_x + self.slot_width / 2


@dataclass(frozen=True)
class Weeks:
    """The miles of each week, as bars."""

    top: float
    ticks: list[Tick]
    weeks: list[Week]
    best: Week | None
    # The miles a week that hold an even pace. None for a year with no goal.
    pace: float | None
    pace_y: float | None

    @property
    def started(self) -> list[Week]:
        return [week for week in self.weeks if week.started]


@dataclass(frozen=True)
class Cell:
    day: date
    x: int
    y: int
    # 0 is a day with no ruck. 1 to 4 get darker with the miles.
    level: int
    # True for a day after the newest day.
    ahead: bool
    text: str
    ruck_id: int | None


@dataclass(frozen=True)
class CalendarMonth:
    first_day: date
    cells: list[Cell]
    days_out: int
    miles: float
    # The most miles in one day. None for a month with no ruck.
    longest_day: float | None


@dataclass(frozen=True)
class Records:
    longest: Outing
    best_week: Week | None
    # The most days in a row with a ruck.
    streak: int
    streak_end: date
    # True when the streak can still grow.
    streak_open: bool
    # None when no ruck has a climb.
    climb_ft: float | None


@dataclass(frozen=True)
class Tally:
    year: int
    # The newest day the charts show.
    last_day: date
    rucks: int
    miles: float
    months: list[MonthMark]
    burn: Burn
    weeks: Weeks
    calendar: list[CalendarMonth]
    level_names: list[str]
    records: Records


# ---------- Dates ----------


def days_in(year: int) -> int:
    return (date(year, 12, 31) - date(year, 1, 1)).days + 1


def day_number(day: date) -> int:
    """Return 1 for 1 January."""
    return (day - date(day.year, 1, 1)).days + 1


def each_day(first: date, last: date) -> Iterator[date]:
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


def week_spans(year: int) -> list[tuple[date, date]]:
    """Split the year into weeks that start on Sunday. The first and last weeks can be short."""
    end = date(year, 12, 31)
    spans = []
    first = date(year, 1, 1)
    while first <= end:
        # weekday() counts from Monday as 0, so Saturday is 5.
        to_saturday = (5 - first.weekday()) % 7
        last = min(first + timedelta(days=to_saturday), end)
        spans.append((first, last))
        first = last + timedelta(days=1)
    return spans


def x_at(days_done: float, days: int) -> float:
    """Turn a count of days from 1 January into a position across."""
    return 100.0 * days_done / days


# ---------- The scale up the side ----------


def round_step(top: float, most: int = 5) -> float:
    """Return a round step: 1, 2 or 5 times a power of ten. At most `most` steps reach `top`."""
    if top <= 0:
        return 1.0
    power = 10.0 ** math.floor(math.log10(top / most))
    for times in (1, 2, 5):
        if top / (times * power) <= most + 1e-9:
            return times * power
    return 10 * power


def scale_top(top: float, step: float) -> float:
    """Return the first multiple of `step` at or over `top`."""
    return max(math.ceil(top / step - 1e-9), 1) * step


def y_at(value: float, top: float) -> float:
    """Turn miles into pixels down from the top of the drawing."""
    return round(PLOT_TOP + PLOT_HEIGHT * (1 - value / top), 1)


def ticks_for(top: float, step: float) -> list[Tick]:
    """Return a tick at each step, from 0 at the baseline to the top."""
    places = max(0, -math.floor(math.log10(step)))
    count = round(top / step)
    return [Tick(y=y_at(n * step, top), label=f"{n * step:,.{places}f}") for n in range(count + 1)]


# ---------- The rucks, by day ----------


def days_with_rucks(outings: Iterable[Outing]) -> dict[date, Day]:
    """Add up the rucks of each day."""
    by_day: dict[date, list[Outing]] = {}
    for outing in outings:
        by_day.setdefault(outing.day, []).append(outing)

    return {
        day: Day(
            day=day,
            miles=sum(outing.miles for outing in group),
            rucks=len(group),
            ruck_id=max(group, key=lambda outing: outing.miles).ruck_id,
        )
        for day, group in by_day.items()
    }


def count_rucks(count: int) -> str:
    return "1 ruck" if count == 1 else f"{count} rucks"


def month_marks(year: int) -> list[MonthMark]:
    days = days_in(year)
    marks = []
    for month in range(1, 13):
        first = date(year, month, 1)
        after = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        start = day_number(first) - 1
        end = start + (after - first).days
        marks.append(MonthMark(x=x_at(start, days), label_x=x_at((start + end) / 2, days), first_day=first))
    return marks


# ---------- The miles line ----------


def build_burn(
    by_day: dict[date, Day], year: int, last_day: date, target: float | None, last_day_open: bool
) -> Burn:
    """Draw the total at the end of each day, from 1 January to `last_day`.

    `last_day_open` is True when that day is today. The even pace does not count it yet.
    """
    days = days_in(year)
    per_day = target / days if target else None

    totals = []
    running = 0.0
    for day in each_day(date(year, 1, 1), last_day):
        if day in by_day:
            running += by_day[day].miles
        totals.append(running)

    def total_on(day: date) -> float:
        return totals[day_number(day) - 1]

    def pace_on(day: date) -> float | None:
        if per_day is None:
            return None
        done = day_number(day)
        if last_day_open and day == last_day:
            # Today is not finished. The Trailhead page counts the same way.
            done -= 1
        return per_day * done

    high = max(running, target or 0.0)
    step = round_step(high)
    top = scale_top(high, step)

    points = [f"0,{top:.1f}"] + [f"{number},{top - total:.1f}" for number, total in enumerate(totals, start=1)]
    line = "M" + " L".join(points)
    area = f"{line} L{len(totals)},{top:.1f} L0,{top:.1f} Z"

    stops = []
    for first, last in week_spans(year):
        if first > last_day:
            break
        last = min(last, last_day)
        text = f"Through {day_month(last)}: {fmt_miles(total_on(last))} miles."
        pace = pace_on(last)
        if pace is not None:
            text += f" An even pace is {fmt_miles(pace)}."
        stops.append(
            Stop(
                x=x_at(day_number(first) - 1, days),
                width=x_at(day_number(last) - day_number(first) + 1, days),
                mark_x=x_at(day_number(last), days),
                mark_y=y_at(total_on(last), top),
                text=text,
            )
        )

    rows = []
    for month in range(1, last_day.month + 1):
        first = date(year, month, 1)
        after = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        last = min(after - timedelta(days=1), last_day)
        in_month = [by_day[day] for day in each_day(first, last) if day in by_day]
        pace = pace_on(last)
        rows.append(
            MonthRow(
                first_day=first,
                rucks=sum(day.rucks for day in in_month),
                miles=sum(day.miles for day in in_month),
                total=total_on(last),
                pace=pace,
                ahead_by=None if pace is None else total_on(last) - pace,
            )
        )

    met_on = None
    if target:
        for number, total in enumerate(totals):
            if total >= target:
                met_on = date(year, 1, 1) + timedelta(days=number)
                break

    pace_now = pace_on(last_day)
    end_x = x_at(len(totals), days)
    if pace_now is not None and running < pace_now:
        # Behind the pace, the pace line runs over the dot. The label goes under the dot, on the open side.
        label_left = end_x > LABEL_LEFT_AFTER
        label_below = not label_left
    else:
        # Ahead, the pace line runs under the dot. The label goes over the miles line.
        label_left = end_x >= LABEL_LEFT_FROM
        label_below = False

    return Burn(
        days=days,
        top=top,
        line=line,
        area=area,
        ticks=ticks_for(top, step),
        total=running,
        end_x=end_x,
        end_y=y_at(running, top),
        label_left=label_left,
        label_below=label_below,
        pace_y=None if target is None else y_at(target, top),
        pace_now=pace_now,
        stops=stops,
        rows=rows,
        met_on=met_on,
    )


# ---------- The weeks ----------


def build_weeks(by_day: dict[date, Day], year: int, last_day: date, target: float | None) -> Weeks:
    days = days_in(year)
    pace = target / days * 7 if target else None

    sums = []
    for first, last in week_spans(year):
        in_week = [by_day[day] for day in each_day(first, last) if day in by_day]
        sums.append((first, last, sum(day.rucks for day in in_week), sum(day.miles for day in in_week)))

    most = max(miles for _, _, _, miles in sums)
    high = max(most, pace or 0.0)
    step = round_step(high)
    top = scale_top(high, step)

    weeks = []
    best_found = False
    for first, last, rucks, miles in sums:
        slot_x = x_at(day_number(first) - 1, days)
        slot_width = x_at((last - first).days + 1, days)
        width = slot_width * BAR_SHARE
        y = round(PLOT_HEIGHT * (1 - miles / top), 1)

        # The first week with the most miles is the best one.
        best = miles > 0 and miles == most and not best_found
        best_found = best_found or best

        if rucks:
            text = f"Week of {day_month(first)}: {fmt_miles(miles)} miles in {count_rucks(rucks)}."
        else:
            text = f"Week of {day_month(first)}: no rucks."

        weeks.append(
            Week(
                first_day=first,
                last_day=last,
                rucks=rucks,
                miles=miles,
                started=first <= last_day,
                best=best,
                slot_x=slot_x,
                slot_width=slot_width,
                x=slot_x + (slot_width - width) / 2,
                width=width,
                y=y,
                height=round(PLOT_HEIGHT - y + BAR_TAIL, 1),
                text=text,
            )
        )

    return Weeks(
        top=top,
        ticks=ticks_for(top, step),
        weeks=weeks,
        best=next((week for week in weeks if week.best), None),
        pace=pace,
        pace_y=None if pace is None else y_at(pace, top),
    )


# ---------- The calendar ----------


def level_of(miles: float) -> int:
    """Return 1 to 4. A longer day gets a higher level."""
    return 1 + sum(1 for start in LEVEL_STARTS if miles >= start)


def level_names() -> list[str]:
    """Name the four levels for the key under the calendar."""
    first, second, third = (f"{start:g}" for start in LEVEL_STARTS)
    return [f"under {first} miles", f"{first} to {second}", f"{second} to {third}", f"{third} or more"]


def build_calendar(by_day: dict[date, Day], year: int, last_day: date) -> list[CalendarMonth]:
    months = []
    for month in range(1, 13):
        first = date(year, month, 1)
        after = date(year + 1, 1, 1) if month == 12 else date(year, month + 1, 1)
        # Sunday is the first column. weekday() counts from Monday as 0.
        lead = (first.weekday() + 1) % 7

        cells = []
        for day in each_day(first, after - timedelta(days=1)):
            place = lead + day.day - 1
            out = by_day.get(day)
            text = ""
            if out is not None:
                text = f"{short_date(day)}: {fmt_miles(out.miles)} miles"
                if out.rucks > 1:
                    text += f" in {count_rucks(out.rucks)}"
            cells.append(
                Cell(
                    day=day,
                    x=(place % 7) * CELL_STEP,
                    y=(place // 7) * CELL_STEP,
                    level=0 if out is None else level_of(out.miles),
                    ahead=day > last_day,
                    text=text,
                    ruck_id=None if out is None else out.ruck_id,
                )
            )

        out_days = [by_day[cell.day] for cell in cells if cell.day in by_day]
        months.append(
            CalendarMonth(
                first_day=first,
                cells=cells,
                days_out=len(out_days),
                miles=sum(day.miles for day in out_days),
                longest_day=max((day.miles for day in out_days), default=None),
            )
        )
    return months


# ---------- The records ----------


def longest_streak(days: Iterable[date]) -> tuple[int, date | None]:
    """Return the most days in a row, and the last day of that run. The newest run wins a tie."""
    best = 0
    best_end = None
    run = 0
    before = None
    for day in sorted(set(days)):
        run = run + 1 if before is not None and day - before == timedelta(days=1) else 1
        if run >= best:
            best, best_end = run, day
        before = day
    return best, best_end


def build_records(
    outings: list[Outing], by_day: dict[date, Day], weeks: Weeks, last_day: date, last_day_open: bool
) -> Records:
    streak, streak_end = longest_streak(by_day)
    climbs = [outing.climb_ft for outing in outings if outing.climb_ft is not None]
    return Records(
        # The first of two equal rucks keeps the record.
        longest=max(sorted(outings, key=lambda outing: (outing.day, outing.ruck_id)), key=lambda outing: outing.miles),
        best_week=weeks.best,
        streak=streak,
        streak_end=streak_end,
        # A streak that ends yesterday can still grow today.
        streak_open=last_day_open and streak_end >= last_day - timedelta(days=1),
        climb_ft=sum(climbs) if climbs else None,
    )


# ---------- All of it ----------


def build_tally(outings: Iterable[Outing], year: int, today: date, target: float | None) -> Tally | None:
    """Work out each chart of one year. Return None for a year with no ruck.

    `target` is the goal in miles. Give None for a year with no goal.
    """
    in_year = [outing for outing in outings if outing.day.year == year]
    if not in_year:
        return None

    newest = max(outing.day for outing in in_year)
    last_day = min(max(today, newest), date(year, 12, 31))
    last_day_open = last_day == today

    by_day = days_with_rucks(in_year)
    weeks = build_weeks(by_day, year, last_day, target)
    return Tally(
        year=year,
        last_day=last_day,
        rucks=len(in_year),
        miles=sum(outing.miles for outing in in_year),
        months=month_marks(year),
        burn=build_burn(by_day, year, last_day, target, last_day_open),
        weeks=weeks,
        calendar=build_calendar(by_day, year, last_day),
        level_names=level_names(),
        records=build_records(in_year, by_day, weeks, last_day, last_day_open),
    )
