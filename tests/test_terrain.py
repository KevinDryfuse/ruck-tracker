import struct
from pathlib import Path

import pytest

from app.terrain import VOID, Terrain, climb_of, climb_over_terrain, tile_name
from tests.test_health import WORKOUT

# A small terrain file for the tests: 11 rows of 11 heights, one each tenth of a degree.
SIDE = 11


def slope(lat: float, lon: float) -> float:
    """Ground that rises 1000 metres for each degree north and 100 for each degree east."""
    return 1000 * (lat - 37) + 100 * (lon + 123)


def write_tile(folder: Path | str, name: str = "N37W123", ground=slope, south: int = 37, west: int = -123) -> Path:
    """Write a terrain file. The north row comes first, the same as a real file."""
    heights = []
    for row in range(SIDE):
        lat = south + 1 - row / (SIDE - 1)
        for col in range(SIDE):
            heights.append(round(ground(lat, west + col / (SIDE - 1))))
    path = Path(folder) / f"{name}.hgt"
    path.write_bytes(struct.pack(f">{len(heights)}h", *heights))
    return path


def north_from(lat: float, metres_up: float, lon: float = -122.5, count: int = 10) -> tuple:
    """A route that goes north on the slope until it is this much higher. No altitude, like Strava."""
    return tuple((lat + (metres_up / 1000) * index / count, lon, 0.0, 0) for index in range(count + 1))


def hike_on_a_hill() -> dict:
    """A workout with no climb of its own. Its route goes up 30 metres on the slope."""
    route = [{"latitude": lat, "longitude": lon, "altitude": 0} for lat, lon, _, _ in north_from(37.70, 30)]
    return {key: value for key, value in {**WORKOUT, "route": route}.items() if key != "elevationUp"}


# ---------- The name of a file ----------


@pytest.mark.parametrize(
    ("lat", "lon", "name"),
    [
        (39.05, -84.53, "N39W085"),
        (38.99, -84.01, "N38W085"),
        (0.5, 0.5, "N00E000"),
        (-0.5, -0.5, "S01W001"),
        (-33.9, 151.2, "S34E151"),
    ],
)
def test_a_file_is_named_for_its_south_west_corner(lat, lon, name):
    assert tile_name(lat, lon) == name


# ---------- The height of the ground ----------


def test_the_height_at_a_grid_point_is_the_height_in_the_file(tmp_path):
    write_tile(tmp_path)

    with Terrain(tmp_path) as terrain:
        assert terrain.height(37.5, -122.5) == pytest.approx(550)
        assert terrain.height(37.0, -123.0) == pytest.approx(0)


def test_the_height_between_grid_points_is_a_blend(tmp_path):
    write_tile(tmp_path)

    with Terrain(tmp_path) as terrain:
        assert terrain.height(37.25, -122.75) == pytest.approx(275)
        assert terrain.height(37.999, -122.001) == pytest.approx(slope(37.999, -122.001))


def test_a_point_with_no_height_in_the_file_has_no_height(tmp_path):
    write_tile(tmp_path, ground=lambda lat, lon: VOID if lat > 37.85 else 200)

    with Terrain(tmp_path) as terrain:
        assert terrain.height(37.95, -122.5) is None
        assert terrain.height(37.5, -122.5) == pytest.approx(200)


def test_a_missing_file_gives_no_height_and_is_named(tmp_path):
    with Terrain(tmp_path) as terrain:
        assert terrain.height(37.5, -122.5) is None
        assert terrain.missing == {"N37W123"}


def test_a_file_of_the_wrong_size_counts_as_missing(tmp_path):
    # A terrain file is a square grid of 2-byte heights. 11 bytes is not one.
    (tmp_path / "N37W123.hgt").write_bytes(b"not terrain")

    with Terrain(tmp_path) as terrain:
        assert terrain.height(37.5, -122.5) is None
        assert terrain.missing == {"N37W123"}


# ---------- The climb of a list of heights ----------


def steps(start: float, end: float, count: int = 10) -> list[float]:
    """Heights in a straight line from start to end."""
    return [start + (end - start) * index / count for index in range(count + 1)]


def test_a_steady_rise_is_the_climb():
    assert climb_of(steps(100, 130)) == pytest.approx(30)


def test_a_descent_is_no_climb():
    assert climb_of(steps(130, 100)) == 0


def test_each_rise_counts():
    assert climb_of(steps(100, 120) + steps(120, 105) + steps(105, 125)) == pytest.approx(40)


def test_a_rise_after_a_descent_counts_from_the_low_point():
    assert climb_of(steps(100, 90) + steps(90, 100)) == pytest.approx(10)
    assert climb_of([100, 98, 105]) == pytest.approx(7)


def test_a_small_dip_does_not_end_a_rise():
    assert climb_of(steps(100, 110) + steps(110, 108) + steps(108, 120)) == pytest.approx(20)


def test_noise_under_the_step_is_no_climb():
    assert climb_of([100, 101, 100, 102, 100.5, 101.5, 100, 102, 101, 100] * 5) == 0


@pytest.mark.parametrize("heights", [[], [100.0]])
def test_fewer_than_two_heights_is_no_climb(heights):
    assert climb_of(heights) is None


# ---------- The climb of a route ----------


def test_the_climb_of_a_route_comes_from_the_ground(tmp_path):
    write_tile(tmp_path)

    found = climb_over_terrain(tmp_path, north_from(37.70, 30))

    assert found.climb_m == pytest.approx(30)
    assert found.missing == ()


def test_a_route_that_goes_up_and_back_counts_the_rise_once(tmp_path):
    write_tile(tmp_path)
    up = north_from(37.70, 30)

    assert climb_over_terrain(tmp_path, up + up[::-1]).climb_m == pytest.approx(30)


def test_a_route_off_the_files_has_no_climb(tmp_path):
    write_tile(tmp_path)
    # The route starts in the file and ends one degree north of it.
    route = north_from(37.99, 30)

    found = climb_over_terrain(tmp_path, route)

    assert found.climb_m is None
    assert found.missing == ("N38W123",)


def test_no_route_is_no_climb(tmp_path):
    assert climb_over_terrain(tmp_path, ()).climb_m is None
