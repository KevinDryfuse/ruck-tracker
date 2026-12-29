"""The tally page: the maths of its charts, and the page itself."""

from __future__ import annotations

from datetime import date
from itertools import pairwise
from zoneinfo import ZoneInfo

import pytest

from app.demo import seed
from app.goal import goal_status
from app.tally import (
    BAR_SHARE,
    BAR_TAIL,
    BASELINE,
    CELL,
    MONTH_HEIGHT,
    MONTH_WIDTH,
    PLOT_HEIGHT,
    PLOT_TOP,
    Outing,
    build_tally,
    day_number,
    days_in,
    days_with_rucks,
    level_names,
    level_of,
    longest_streak,
    month_marks,
    round_step,
    scale_top,
    ticks_for,
    week_spans,
    y_at,
)

GOAL = 1500.0


def outing(ruck_id: int, month: int, day: int, miles: float, climb_ft: float | None = None) -> Outing:
    return Outing(ruck_id=ruck_id, day=date(2027, month, day), miles=miles, climb_ft=climb_ft)


# Two rucks in the first two weeks of 2027. 1 January 2027 is a Friday.
FIRST_RUCKS = [outing(1, 1, 1, 4.0), outing(2, 1, 3, 6.0)]


def first_tally(today: date = date(2027, 1, 10), target: float | None = GOAL):
    return build_tally(FIRST_RUCKS, 2027, today, target)


# ---------- The scale up the side ----------


@pytest.mark.parametrize(
    ("top", "step"),
    [(1500, 500), (1600, 500), (41, 10), (28.8, 10), (5, 1), (3.2, 1), (0.03, 0.01), (0, 1)],
)
def test_step_is_round(top, step):
    assert round_step(top) == pytest.approx(step)


def test_scale_stops_on_a_step():
    assert scale_top(1500, 500) == 1500
    assert scale_top(1501, 500) == 2000
    assert scale_top(0, 1) == 1


def test_ticks_run_from_the_baseline_to_the_top():
    ticks = ticks_for(1500, 500)

    assert [tick.label for tick in ticks] == ["0", "500", "1,000", "1,500"]
    assert ticks[0].y == BASELINE
    assert ticks[-1].y == PLOT_TOP


def test_small_ticks_keep_their_decimals():
    assert [tick.label for tick in ticks_for(0.03, 0.01)] == ["0.00", "0.01", "0.02", "0.03"]


def test_miles_turn_into_pixels():
    assert y_at(0, 1500) == BASELINE
    assert y_at(750, 1500) == PLOT_TOP + PLOT_HEIGHT / 2
    assert y_at(1500, 1500) == PLOT_TOP


# ---------- Dates ----------


def test_weeks_start_on_sunday():
    spans = week_spans(2027)

    # The first week has two days: Friday and Saturday.
    assert spans[0] == (date(2027, 1, 1), date(2027, 1, 2))
    assert spans[1] == (date(2027, 1, 3), date(2027, 1, 9))
    assert spans[-1] == (date(2027, 12, 26), date(2027, 12, 31))
    assert len(spans) == 53
    assert all(first.weekday() == 6 for first, _ in spans[1:])


def test_weeks_cover_each_day_once():
    for year in (2027, 2028):
        spans = week_spans(year)

        assert sum((last - first).days + 1 for first, last in spans) == days_in(year)
        # Each week starts on the day after the week before it ends.
        assert all((later[0] - earlier[1]).days == 1 for earlier, later in pairwise(spans))


def test_month_marks_cross_the_whole_width():
    marks = month_marks(2027)

    assert len(marks) == 12
    assert marks[0].x == 0
    assert marks[1].x == pytest.approx(100 * 31 / 365)
    assert marks[0].label_x == pytest.approx(100 * 15.5 / 365)
    assert marks[-1].label_x < 100


def test_a_leap_year_has_one_more_day():
    assert days_in(2027) == 365
    assert days_in(2028) == 366
    assert day_number(date(2028, 12, 31)) == 366


# ---------- The rucks, by day ----------


def test_a_day_adds_up_its_rucks():
    days = days_with_rucks([outing(1, 2, 1, 3.0), outing(2, 2, 1, 5.5), outing(3, 2, 2, 4.0)])

    assert days[date(2027, 2, 1)].miles == 8.5
    assert days[date(2027, 2, 1)].rucks == 2
    # The day links to its longest ruck.
    assert days[date(2027, 2, 1)].ruck_id == 2
    assert days[date(2027, 2, 2)].rucks == 1


def test_no_tally_for_a_year_with_no_ruck():
    assert build_tally([], 2027, date(2027, 3, 1), GOAL) is None
    assert build_tally(FIRST_RUCKS, 2026, date(2027, 3, 1), None) is None


def test_tally_counts_only_its_year():
    rucks = [*FIRST_RUCKS, Outing(ruck_id=9, day=date(2026, 12, 31), miles=50.0)]

    tally = build_tally(rucks, 2027, date(2027, 1, 10), GOAL)

    assert tally.rucks == 2
    assert tally.miles == 10.0


# ---------- The miles line ----------


def test_line_climbs_to_today():
    burn = first_tally().burn

    assert burn.days == 365
    assert burn.top == 1500
    assert burn.line.startswith("M0,1500.0 L1,1496.0 L2,1496.0 L3,1490.0 ")
    assert burn.line.endswith(" L10,1490.0")
    assert burn.area == burn.line + " L10,1500.0 L0,1500.0 Z"
    assert burn.total == 10.0
    assert burn.end_x == pytest.approx(100 * 10 / 365)
    assert burn.end_y == y_at(10.0, 1500)


def test_pace_matches_the_trailhead():
    today = date(2027, 1, 10)
    status = goal_status(year=2027, target_miles=GOAL, miles_done=10.0, today=today)

    burn = first_tally(today).burn

    # Today is not finished, so the pace counts nine days.
    assert burn.pace_now == pytest.approx(status.pace_miles)
    assert burn.rows[-1].ahead_by == pytest.approx(status.ahead_by)
    assert burn.pace_y == PLOT_TOP


def test_a_finished_year_runs_to_its_last_day():
    burn = first_tally(today=date(2028, 2, 1)).burn

    assert burn.end_x == 100
    assert burn.pace_now == pytest.approx(GOAL)
    assert len(burn.rows) == 12
    assert burn.rows[0].pace == pytest.approx(GOAL / 365 * 31)
    assert burn.rows[-1].total == 10.0


def test_a_year_with_no_goal_has_no_pace():
    burn = first_tally(target=None).burn

    assert burn.pace_y is None
    assert burn.pace_now is None
    assert burn.rows[0].pace is None
    assert burn.rows[0].ahead_by is None
    # The scale fits the miles.
    assert burn.top == 10
    assert all("pace" not in stop.text for stop in burn.stops)


def test_scale_grows_past_the_goal():
    tally = build_tally([outing(1, 6, 1, 1600.0)], 2027, date(2027, 6, 2), GOAL)

    assert tally.burn.top == 2000
    assert tally.burn.pace_y == y_at(GOAL, 2000)


def test_label_behind_the_pace_goes_under_the_dot():
    early = first_tally(today=date(2027, 1, 10)).burn
    late = first_tally(today=date(2027, 11, 20)).burn

    # The open side is on the right.
    assert (early.label_left, early.label_below) == (False, True)
    # Near the right edge the label has no room there.
    assert (late.label_left, late.label_below) == (True, False)


def test_label_ahead_of_the_pace_goes_over_the_line():
    january = build_tally([outing(1, 1, 1, 80.0)], 2027, date(2027, 1, 10), GOAL).burn
    june = build_tally([outing(1, 1, 1, 900.0)], 2027, date(2027, 6, 15), GOAL).burn

    # In January the label has no room on the left.
    assert (january.label_left, january.label_below) == (False, False)
    assert (june.label_left, june.label_below) == (True, False)


def test_label_with_no_goal_goes_over_the_line():
    burn = first_tally(today=date(2027, 6, 15), target=None).burn

    assert (burn.label_left, burn.label_below) == (True, False)


def test_each_week_so_far_has_a_stop():
    burn = first_tally().burn

    assert [stop.text for stop in burn.stops] == [
        "Through Jan 2: 4.0 miles. An even pace is 8.2.",
        "Through Jan 9: 10.0 miles. An even pace is 37.0.",
        # Sunday 10 January is today. It does not count for the pace yet.
        "Through Jan 10: 10.0 miles. An even pace is 37.0.",
    ]
    assert burn.stops[0].x == 0
    assert burn.stops[0].width == pytest.approx(100 * 2 / 365)
    assert burn.stops[1].x == pytest.approx(100 * 2 / 365)
    assert burn.stops[1].mark_x == pytest.approx(100 * 9 / 365)
    assert burn.stops[1].mark_y == y_at(10.0, 1500)


def test_a_ruck_after_today_still_shows():
    tally = build_tally([*FIRST_RUCKS, outing(3, 1, 20, 5.0)], 2027, date(2027, 1, 10), GOAL)

    assert tally.last_day == date(2027, 1, 20)
    assert tally.burn.total == 15.0
    assert tally.burn.end_x == pytest.approx(100 * 20 / 365)
    # 20 January counts in full: it is not today.
    assert tally.burn.pace_now == pytest.approx(GOAL / 365 * 20)


# ---------- The weeks ----------


def test_weeks_add_up_their_miles():
    weeks = first_tally().weeks

    assert [(week.miles, week.rucks) for week in weeks.weeks[:3]] == [(4.0, 1), (6.0, 1), (0.0, 0)]
    assert [week.text for week in weeks.weeks[:3]] == [
        "Week of Jan 1: 4.0 miles in 1 ruck.",
        "Week of Jan 3: 6.0 miles in 1 ruck.",
        "Week of Jan 10: no rucks.",
    ]
    assert len(weeks.weeks) == 53
    assert [week.first_day for week in weeks.started] == [date(2027, 1, 1), date(2027, 1, 3), date(2027, 1, 10)]


def test_the_weekly_pace_sets_the_scale():
    weeks = first_tally().weeks

    assert weeks.pace == pytest.approx(GOAL / 365 * 7)
    assert weeks.top == 30
    assert weeks.pace_y == y_at(weeks.pace, 30)


def test_a_bar_stands_on_the_baseline():
    weeks = first_tally().weeks
    week = weeks.weeks[1]

    assert week.slot_x == pytest.approx(100 * 2 / 365)
    assert week.slot_width == pytest.approx(100 * 7 / 365)
    assert week.width == pytest.approx(week.slot_width * BAR_SHARE)
    # The bar sits in the middle of its week.
    assert week.x - week.slot_x == pytest.approx(week.slot_x + week.slot_width - week.x - week.width)
    assert week.y == PLOT_HEIGHT * (1 - 6 / 30)
    assert week.y + week.height == PLOT_HEIGHT + BAR_TAIL


def test_the_first_best_week_keeps_the_record():
    tally = build_tally(
        [outing(1, 1, 4, 6.0), outing(2, 1, 12, 9.0), outing(3, 1, 20, 9.0)], 2027, date(2027, 2, 1), GOAL
    )

    assert [week.best for week in tally.weeks.weeks[:5]] == [False, False, True, False, False]
    assert tally.weeks.best.first_day == date(2027, 1, 10)
    assert tally.records.best_week is tally.weeks.best


def test_weeks_with_no_goal_fit_the_miles():
    weeks = first_tally(target=None).weeks

    assert weeks.pace is None
    assert weeks.pace_y is None
    assert weeks.top == 6


# ---------- The calendar ----------


def test_levels_get_darker_with_the_miles():
    assert [level_of(miles) for miles in (0.5, 2.9, 3.0, 5.9, 6.0, 8.9, 9.0, 20.0)] == [1, 1, 2, 2, 3, 3, 4, 4]
    assert level_names() == ["under 3 miles", "3 to 6", "6 to 9", "9 or more"]


def test_calendar_puts_sunday_first():
    january = first_tally().calendar[0]
    by_day = {cell.day.day: cell for cell in january.cells}

    # 1 January 2027 is a Friday: the sixth column of the first row.
    assert (by_day[1].x, by_day[1].y) == (50, 0)
    assert (by_day[2].x, by_day[2].y) == (60, 0)
    assert (by_day[3].x, by_day[3].y) == (0, 10)
    assert (by_day[31].x, by_day[31].y) == (0, 50)


def test_calendar_marks_each_kind_of_day():
    january = first_tally().calendar[0]
    by_day = {cell.day.day: cell for cell in january.cells}

    assert (by_day[1].level, by_day[1].ruck_id, by_day[1].text) == (2, 1, "Fri, Jan 1: 4.0 miles")
    assert (by_day[3].level, by_day[3].ruck_id) == (3, 2)
    assert (by_day[2].level, by_day[2].ruck_id, by_day[2].text) == (0, None, "")
    assert not by_day[10].ahead
    assert by_day[11].ahead
    assert (january.days_out, january.miles, january.longest_day) == (2, 10.0, 6.0)


def test_calendar_says_when_a_day_has_two_rucks():
    tally = build_tally([outing(1, 3, 6, 3.0), outing(2, 3, 6, 4.5)], 2027, date(2027, 3, 7), GOAL)
    cell = next(cell for cell in tally.calendar[2].cells if cell.day.day == 6)

    assert cell.text == "Sat, Mar 6: 7.5 miles in 2 rucks"
    assert cell.ruck_id == 2


def test_each_month_fits_its_drawing():
    for year in (2027, 2028):
        calendar = build_tally([Outing(1, date(year, 1, 1), 4.0)], year, date(year, 1, 2), None).calendar

        assert [len(month.cells) for month in calendar] == [
            31, 29 if year == 2028 else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31,
        ]  # fmt: skip
        for month in calendar:
            assert max(cell.x for cell in month.cells) + CELL <= MONTH_WIDTH
            assert max(cell.y for cell in month.cells) + CELL <= MONTH_HEIGHT
            assert len({(cell.x, cell.y) for cell in month.cells}) == len(month.cells)


def test_a_month_with_no_ruck_has_no_longest_day():
    february = first_tally(today=date(2027, 3, 1)).calendar[1]

    assert (february.days_out, february.miles, february.longest_day) == (0, 0, None)


# ---------- The records ----------


def test_streak_counts_days_in_a_row():
    days = [date(2027, 1, day) for day in (1, 2, 3, 5, 6, 7, 9)]

    # Two runs of three. The newest one wins.
    assert longest_streak(days) == (3, date(2027, 1, 7))
    assert longest_streak([]) == (0, None)
    assert longest_streak([date(2027, 1, 4), date(2027, 1, 4)]) == (1, date(2027, 1, 4))


def test_streak_crosses_a_month():
    assert longest_streak([date(2027, 1, 31), date(2027, 2, 1)]) == (2, date(2027, 2, 1))


def test_records_pick_the_longest_ruck():
    tally = build_tally(
        [outing(1, 1, 4, 6.0, climb_ft=300.0), outing(2, 1, 5, 9.5), outing(3, 1, 6, 9.5, climb_ft=450.0)],
        2027,
        date(2027, 1, 6),
        GOAL,
    )
    records = tally.records

    # The first of two equal rucks keeps the record.
    assert records.longest.ruck_id == 2
    assert records.streak == 3
    assert records.streak_end == date(2027, 1, 6)
    assert records.climb_ft == 750.0


def test_a_streak_that_ends_yesterday_is_still_open():
    rucks = [outing(1, 1, 4, 5.0), outing(2, 1, 5, 5.0)]

    assert build_tally(rucks, 2027, date(2027, 1, 5), GOAL).records.streak_open
    assert build_tally(rucks, 2027, date(2027, 1, 6), GOAL).records.streak_open
    assert not build_tally(rucks, 2027, date(2027, 1, 7), GOAL).records.streak_open


def test_a_streak_in_a_finished_year_is_closed():
    rucks = [outing(1, 12, 30, 5.0), outing(2, 12, 31, 5.0)]

    assert not build_tally(rucks, 2027, date(2028, 1, 1), GOAL).records.streak_open


def test_no_climb_is_not_zero():
    assert first_tally().records.climb_ft is None


# ---------- The page ----------


def test_each_page_links_to_the_tally(make_app, client_for):
    client = client_for(make_app())

    assert '<a href="/tally">The tally</a>' in client.get("/").text
    assert '<a href="/tally" aria-current="page">The tally</a>' in client.get("/tally").text


def test_page_with_no_ruck_draws_nothing(make_app, client_for):
    response = client_for(make_app(today=date(2026, 12, 28))).get("/tally")

    assert response.status_code == 200
    assert "The 2027 tally" in response.text
    assert "No miles yet." in response.text
    assert "<svg" not in response.text
    assert "<table" not in response.text


def test_page_draws_three_charts(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 10))
    first = add_ruck(app, date(2027, 1, 1), 4.0)
    second = add_ruck(app, date(2027, 1, 3), 6.0)

    text = client_for(app).get("/tally").text

    assert '<span class="num">2</span> rucks' in text
    assert "Miles against the pace" in text
    assert "Week by week" in text
    assert "Days out" in text
    assert text.count('class="chart-plot"') == 2
    assert text.count('class="cal-grid"') == 12
    assert 'viewBox="0 0 365 1500.0"' in text
    assert "<title>Through Jan 9: 10.0 miles. An even pace is 37.0.</title>" in text
    assert "<title>Week of Jan 3: 6.0 miles in 1 ruck.</title>" in text
    assert f'<a href="/rucks/{first}"><title>Fri, Jan 1: 4.0 miles</title>' in text
    assert f'<a href="/rucks/{second}"><title>Sun, Jan 3: 6.0 miles</title>' in text


def test_page_shows_the_records(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 10))
    add_ruck(app, date(2027, 1, 1), 4.0)
    longest = add_ruck(app, date(2027, 1, 3), 6.0, elevation_gain_m=304.8)

    text = client_for(app).get("/tally").text

    assert "Longest ruck" in text
    assert f'<a href="/rucks/{longest}">Jan 3</a>' in text
    assert "week of Jan 3" in text
    assert "ended Jan 3" in text
    assert '<span class="value">1,000</span> <span class="unit">ft</span>' in text


def test_page_has_each_number_in_a_table(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 2, 2))
    add_ruck(app, date(2027, 1, 1), 4.0)
    add_ruck(app, date(2027, 2, 1), 6.5)

    text = client_for(app).get("/tally").text

    assert text.count("<table") == 3
    assert text.count("<details") == 3
    assert '<th scope="row">January</th>' in text
    assert '<th scope="row">February</th>' in text
    assert '<th scope="row">March</th>' not in text
    # February: 6.5 miles, 10.5 in all, and behind 32 days of an even pace.
    assert '<td class="n">10.5</td>' in text
    assert f'<td class="n">\u2212{1500 / 365 * 32 - 10.5:.1f}</td>' in text
    assert '<th scope="row">Jan 31</th>' in text


def test_page_has_no_inline_style(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 6, 15))
    add_ruck(app, date(2027, 1, 1), 4.0)

    text = client_for(app).get("/tally").text

    # The site's content policy blocks a style attribute and a script.
    assert "style=" not in text
    assert "<script" not in text


def test_a_year_with_no_goal_has_no_pace_line(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 10))
    add_ruck(app, date(2026, 6, 1), 5.0)

    text = client_for(app).get("/tally?year=2026").text

    assert "The 2026 tally" in text
    assert "Miles through the year" in text
    assert "Miles against the pace" not in text
    assert "even pace" not in text
    assert 'class="pace-line"' not in text
    assert text.count('class="chart-plot"') == 2


def test_page_lists_the_goal_year_and_each_year_with_a_ruck(make_app, client_for, add_ruck):
    app = make_app(today=date(2026, 12, 28))
    add_ruck(app, date(2026, 12, 28), 0.03)

    text = client_for(app).get("/tally").text

    assert '<a href="/tally?year=2027" aria-current="page">2027</a>' in text
    assert '<a href="/tally?year=2026">2026</a>' in text
    assert "No miles yet." in text


def test_one_small_ruck_still_draws(make_app, client_for, add_ruck):
    app = make_app(today=date(2026, 12, 28))
    add_ruck(app, date(2026, 12, 28), 0.03)

    response = client_for(app).get("/tally?year=2026")

    assert response.status_code == 200
    assert '<span class="num">1</span> ruck\n' in response.text
    assert "still going" in response.text


def test_a_wild_year_is_not_found(make_app, client_for):
    client = client_for(make_app())

    assert client.get("/tally?year=99999").status_code == 404
    assert client.get("/tally?year=0").status_code == 404


def test_page_is_open_to_each_visitor(locked_app, client_for):
    assert client_for(locked_app).get("/tally").status_code == 200


def test_page_draws_a_busy_year(make_app, client_for):
    app = make_app(today=date(2027, 6, 15))
    with app.state.open_session() as session:
        added = seed(session, 2027, date(2027, 6, 15), ZoneInfo("America/New_York"))

    response = client_for(app).get("/tally")

    assert response.status_code == 200
    assert f'<span class="num">{added}</span> rucks' in response.text
    # 15 June is in the 25th week of 2027.
    assert response.text.count("<title>Week of ") == 25
    assert 23 <= response.text.count('class="week-bar"') <= 25
    # Each day with a ruck links to its page. The longest ruck has one more link.
    assert response.text.count('<a href="/rucks/') == added + 1


# ---------- A past year with a goal ----------


def test_burn_names_the_day_the_total_reached_the_goal():
    outings = [
        Outing(ruck_id=1, day=date(2025, 3, 1), miles=60.0, climb_ft=None),
        Outing(ruck_id=2, day=date(2025, 11, 20), miles=40.0, climb_ft=None),
        Outing(ruck_id=3, day=date(2025, 12, 5), miles=10.0, climb_ft=None),
    ]

    built = build_tally(outings, 2025, date(2027, 1, 10), 100.0)

    assert built.burn.met_on == date(2025, 11, 20)


def test_burn_names_no_day_when_the_goal_was_not_reached():
    outings = [Outing(ruck_id=1, day=date(2025, 3, 1), miles=60.0, climb_ft=None)]

    assert build_tally(outings, 2025, date(2027, 1, 10), 100.0).burn.met_on is None
    assert build_tally(outings, 2025, date(2027, 1, 10), None).burn.met_on is None


def test_a_past_year_with_a_goal_has_a_pace_line(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 10), past_goals=((2025, 100.0),))
    add_ruck(app, date(2025, 3, 1), 60.0)
    add_ruck(app, date(2025, 11, 20), 40.0)

    text = client_for(app).get("/tally?year=2025").text

    assert "The 2025 tally" in text
    assert "Miles against the pace" in text
    assert "The dashed line is an even pace to 100 miles." in text
    assert "The total reached 100 miles on Nov 20." in text
    assert 'class="pace-line"' in text


def test_the_goal_year_keeps_its_own_goal(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 10), past_goals=((2025, 100.0),))
    add_ruck(app, date(2027, 1, 1), 4.0)

    text = client_for(app).get("/tally").text

    assert "The dashed line is an even pace to 1,500 miles." in text
    assert "The total reached" not in text
