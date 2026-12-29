from datetime import date

from app.formatting import (
    day_month,
    day_month_year,
    duration_for_form,
    excerpt,
    fmt_clock,
    fmt_duration,
    fmt_pace,
    fmt_signed_miles,
    fmt_weight,
    long_date,
    month_name,
    month_short,
    month_year,
    paragraphs,
    short_date,
)
from app.units import miles_to_meters


def test_dates():
    day = date(2027, 1, 1)

    assert long_date(day) == "Friday, January 1, 2027"
    assert short_date(day) == "Fri, Jan 1"
    assert month_year(day) == "January 2027"
    assert month_name(day) == "January"
    assert month_short(day) == "Jan"
    assert day_month(day) == "Jan 1"
    assert day_month_year(day) == "Jan 1, 2027"


def test_signed_miles_show_ahead_and_behind():
    assert fmt_signed_miles(12.34) == "+12.3"
    assert fmt_signed_miles(1234.5) == "+1,234.5"
    # A real minus sign, not a hyphen.
    assert fmt_signed_miles(-4) == "\u22124.0"
    assert fmt_signed_miles(0.04) == "0.0"
    assert fmt_signed_miles(-0.04) == "0.0"


def test_duration():
    assert fmt_duration(2700) == "45 min"
    assert fmt_duration(4980) == "1 h 23 min"
    assert fmt_duration(3600) == "1 h 00 min"


def test_clock_is_hours_and_minutes():
    assert fmt_clock(4980) == "1:23"
    assert fmt_clock(2700) == "0:45"


def test_duration_for_form_reads_back_the_same():
    assert duration_for_form(4980) == "1:23"
    assert duration_for_form(5025) == "1:23:45"


def test_pace_is_minutes_for_each_mile():
    # 4 miles in 68 minutes is 17 minutes a mile.
    assert fmt_pace(68 * 60, miles_to_meters(4)) == "17:00"
    assert fmt_pace(3600, 0) is None


def test_weight_drops_a_zero_decimal():
    assert fmt_weight(35.0) == "35"
    assert fmt_weight(37.5) == "37.5"


def test_paragraphs_split_at_empty_lines():
    assert paragraphs("One.\r\n\r\nTwo.\n\n\nThree.") == ["One.", "Two.", "Three."]
    assert paragraphs(None) == []


def test_excerpt_cuts_at_a_word():
    text = "word " * 60

    short = excerpt(text, limit=22)

    assert short == "word word word word…"
    assert excerpt("Short one.") == "Short one."
    assert excerpt(None) == ""
