from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.forms import blank_form, form_for, parse_ruck_form
from app.models import Ruck

EASTERN = ZoneInfo("America/New_York")


def good(**changes) -> dict[str, str]:
    raw = {
        "date": "2027-01-01",
        "time": "06:15",
        "miles": "4.25",
        "duration": "1:12",
        "climb_ft": "410",
        "pack_lb": "35",
        "title": "Night loop",
        "log_entry": "Cold and clear.",
    }
    raw.update(changes)
    return raw


def test_good_form_gives_database_values():
    form = parse_ruck_form(good(), EASTERN)

    assert form.ok
    assert form.errors == {}
    assert form.data.local_date == date(2027, 1, 1)
    # 06:15 in New York in January is 11:15 UTC.
    assert form.data.started_at == datetime(2027, 1, 1, 11, 15)
    assert form.data.distance_m == pytest.approx(4.25 * 1609.344)
    assert form.data.duration_s == 72 * 60
    assert form.data.elevation_gain_m == pytest.approx(410 * 0.3048)
    assert form.data.pack_weight_lb == 35.0
    assert form.data.title == "Night loop"


def test_late_ruck_keeps_its_local_date():
    # 23:30 on 1 January in New York is already 2 January in UTC.
    form = parse_ruck_form(good(time="23:30"), EASTERN)

    assert form.data.local_date == date(2027, 1, 1)
    assert form.data.started_at == datetime(2027, 1, 2, 4, 30)


def test_only_date_and_miles_are_needed():
    form = parse_ruck_form({"date": "2027-01-01", "miles": "3"}, EASTERN)

    assert form.ok
    # No time given. The ruck gets noon, which is 17:00 UTC in January.
    assert form.data.started_at == datetime(2027, 1, 1, 17, 0)
    assert form.data.duration_s is None
    assert form.data.pack_weight_lb is None
    assert form.data.title is None
    assert form.data.log_entry is None


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"date": ""}, "date"),
        ({"date": "01/01/2027"}, "date"),
        ({"time": "25:00"}, "time"),
        ({"miles": ""}, "miles"),
        ({"miles": "four"}, "miles"),
        ({"miles": "0"}, "miles"),
        ({"miles": "250"}, "miles"),
        ({"duration": "1:99"}, "duration"),
        ({"climb_ft": "-10"}, "climb_ft"),
        ({"pack_lb": "900"}, "pack_lb"),
        ({"title": "x" * 201}, "title"),
    ],
)
def test_bad_value_marks_its_field(changes, field):
    form = parse_ruck_form(good(**changes), EASTERN)

    assert not form.ok
    assert list(form.errors) == [field]


def test_bad_form_keeps_the_typed_text():
    form = parse_ruck_form(good(miles="four"), EASTERN)

    assert form.values["miles"] == "four"
    assert form.values["title"] == "Night loop"


def test_blank_form_starts_today_with_the_last_pack_weight():
    form = blank_form(date(2027, 2, 3), 37.5)

    assert form.values["date"] == "2027-02-03"
    assert form.values["pack_lb"] == "37.5"
    assert form.values["miles"] == ""


def test_saved_ruck_fills_the_form_and_reads_back_the_same():
    first = parse_ruck_form(good(time="23:30", duration="1:12:30"), EASTERN)
    ruck = Ruck()
    first.data.apply_to(ruck)

    again = parse_ruck_form(form_for(ruck, EASTERN).values, EASTERN)

    assert form_for(ruck, EASTERN).values["time"] == "23:30"
    assert again.data == first.data
