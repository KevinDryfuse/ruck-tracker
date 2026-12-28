import pytest

from app.units import feet_to_meters, meters_to_feet, meters_to_miles, miles_to_meters, parse_duration


def test_miles_and_metres():
    assert miles_to_meters(1) == pytest.approx(1609.344)
    assert meters_to_miles(miles_to_meters(4.25)) == pytest.approx(4.25)


def test_feet_and_metres():
    assert feet_to_meters(1000) == pytest.approx(304.8)
    assert meters_to_feet(feet_to_meters(412)) == pytest.approx(412)


@pytest.mark.parametrize(
    ("text", "seconds"),
    [
        ("", None),
        ("   ", None),
        ("1:23", 4980),
        ("0:45", 2700),
        ("1:23:45", 5025),
        ("85", 5100),
        ("52.5", 3150),
        (" 2:00 ", 7200),
    ],
)
def test_parse_duration(text, seconds):
    assert parse_duration(text) == seconds


@pytest.mark.parametrize("text", ["abc", "1:75", "1:20:99", "1:2:3:4", "-5", "1:", ":30"])
def test_parse_duration_refuses_bad_text(text):
    with pytest.raises(ValueError):
        parse_duration(text)
