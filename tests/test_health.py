from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from app.health import (
    BadPayload,
    BadWorkout,
    is_ruck_type,
    pack_route,
    parse_workout,
    read_workouts,
    unpack_route,
)
from app.units import feet_to_meters, miles_to_meters

HOME = ZoneInfo("America/New_York")

# The shape that the Health Auto Export app sends, export version 2.
WORKOUT = {
    "id": "550e8400-e29b-41d4-a716-446655440000",
    "name": "Hiking",
    "start": "2027-01-01 07:00:00 -0500",
    "end": "2027-01-01 08:12:00 -0500",
    "duration": 4320.4,
    "location": "Outdoor",
    "distance": {"qty": 4.25, "units": "mi"},
    "elevationUp": {"qty": 410, "units": "ft"},
    "heartRate": {"avg": {"qty": 120, "units": "count/min"}},
    "route": [
        {
            "latitude": 37.7749001,
            "longitude": -122.4194001,
            "altitude": 50.52,
            "horizontalAccuracy": 10.0,
            "timestamp": "2027-01-01 07:00:05 -0500",
            "speed": 1.4,
        },
        {
            "latitude": 37.7751,
            "longitude": -122.4196,
            "altitude": 51.0,
            "timestamp": "2027-01-01 07:00:10 -0500",
        },
    ],
}


def test_workouts_are_at_data_workouts():
    assert read_workouts({"data": {"workouts": [WORKOUT]}}) == [WORKOUT]
    assert read_workouts({"workouts": [WORKOUT]}) == [WORKOUT]


def test_an_export_with_no_workouts_is_an_empty_list():
    assert read_workouts({"data": {"metrics": []}}) == []


@pytest.mark.parametrize("payload", [[], "text", 3, None, {"data": []}, {"data": {"workouts": {}}}])
def test_other_json_is_refused(payload):
    with pytest.raises(BadPayload):
        read_workouts(payload)


def test_a_workout_is_read_into_database_units():
    workout = parse_workout(WORKOUT, HOME)

    assert workout.source_id == "550e8400-e29b-41d4-a716-446655440000"
    assert workout.name == "Hiking"
    assert workout.started_at == datetime(2027, 1, 1, 12, 0)
    assert workout.local_date == date(2027, 1, 1)
    assert workout.duration_s == 4320
    assert workout.distance_m == pytest.approx(miles_to_meters(4.25))
    assert workout.elevation_gain_m == pytest.approx(feet_to_meters(410))


def test_metric_units_are_read():
    raw = {**WORKOUT, "distance": {"qty": 5, "units": "km"}, "elevationUp": {"qty": 120, "units": "m"}}

    workout = parse_workout(raw, HOME)

    assert workout.distance_m == pytest.approx(5000)
    assert workout.elevation_gain_m == pytest.approx(120)


def test_the_day_is_the_day_at_home():
    # 11:30 at night in California is the next day in New York.
    workout = parse_workout({**WORKOUT, "start": "2027-01-01 23:30:00 -0800"}, HOME)

    assert workout.local_date == date(2027, 1, 2)
    assert workout.started_at == datetime(2027, 1, 2, 7, 30)


def test_a_workout_needs_only_an_id_and_a_start():
    workout = parse_workout({"id": "abc", "start": "2027-01-01 07:00:00 -0500"}, HOME)

    assert workout.name == ""
    assert workout.duration_s is None
    assert workout.distance_m is None
    assert workout.elevation_gain_m is None
    assert workout.route == ()


@pytest.mark.parametrize(
    "changes",
    [
        {"id": None},
        {"id": "  "},
        {"id": 12},
        {"id": "x" * 129},
        {"start": None},
        {"start": "yesterday"},
        {"start": "2027-01-01 07:00:00"},
        {"distance": 4.25},
        {"distance": {"qty": 4.25, "units": "furlongs"}},
    ],
)
def test_a_bad_workout_is_refused(changes):
    with pytest.raises(BadWorkout):
        parse_workout({**WORKOUT, **changes}, HOME)


def test_a_workout_must_be_an_object():
    with pytest.raises(BadWorkout):
        parse_workout(["Hiking"], HOME)


@pytest.mark.parametrize("qty", [None, "4.25", True, float("nan"), float("inf")])
def test_a_distance_that_is_not_a_number_is_no_distance(qty):
    workout = parse_workout({**WORKOUT, "distance": {"qty": qty, "units": "mi"}}, HOME)

    assert workout.distance_m is None


def test_a_negative_climb_is_dropped():
    workout = parse_workout({**WORKOUT, "elevationUp": {"qty": -5, "units": "ft"}}, HOME)

    assert workout.elevation_gain_m is None


def test_route_points_are_rounded_and_timed_from_the_start():
    workout = parse_workout(WORKOUT, HOME)

    assert workout.route == ((37.7749, -122.4194, 50.5, 5), (37.7751, -122.4196, 51.0, 10))


def test_route_reads_the_version_1_names():
    raw = {**WORKOUT, "route": [{"lat": 37.7749, "lon": -122.4194, "timestamp": "2027-01-01 07:00:05 -0500"}]}

    assert parse_workout(raw, HOME).route == ((37.7749, -122.4194, None, 5),)


def test_route_drops_points_with_no_good_position():
    raw = {
        **WORKOUT,
        "route": [
            "not a point",
            {"latitude": 91, "longitude": 0},
            {"latitude": 0, "longitude": 181},
            {"latitude": "37.7", "longitude": -122.4},
            {"longitude": -122.4},
            {"latitude": 37.7749, "longitude": -122.4194},
        ],
    }

    assert parse_workout(raw, HOME).route == ((37.7749, -122.4194, None, None),)


def test_a_route_that_is_not_a_list_is_no_route():
    assert parse_workout({**WORKOUT, "route": {"latitude": 1}}, HOME).route == ()


def test_a_packed_route_comes_back_the_same():
    route = parse_workout(WORKOUT, HOME).route

    packed = pack_route(route)

    assert isinstance(packed, bytes)
    assert unpack_route(packed) == [list(point) for point in route]


def test_ruck_types_match_a_word_in_the_name():
    types = frozenset({"hiking", "walk"})

    assert is_ruck_type("Hiking", types)
    assert is_ruck_type("Outdoor Walk", types)
    assert not is_ruck_type("Outdoor Run", types)
    assert not is_ruck_type("", types)
