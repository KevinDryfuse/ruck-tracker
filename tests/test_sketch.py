"""The map of a route: what it draws, and what it must never draw."""

import math
import re

import pytest

from app.places import distance_m, move
from app.sketch import (
    LEAST_SHAPE,
    MARGIN,
    MIN_PART_M,
    WIDTH,
    build_sketch,
    frame_for,
    chains,
    crossing,
    scale_bar,
    simplify,
    thin,
    trace,
    visible_parts,
)
from app.tiles import world_px
from tests.test_places import EAST, walk
from tests.test_terrain import write_tile

# The test terrain file covers this spot. Its ground is one flat slope.
START = (37.5, -122.5)
NO_TERRAIN = "no-such-folder"


def circle_at(position: tuple[float, float], radius: float = 800.0) -> tuple[float, float, float]:
    return (*position, radius)


def east_route(metres: float = 4000.0) -> list[tuple]:
    return walk(START, EAST, metres)


def both_ends(route: list[tuple]) -> list[tuple[float, float, float]]:
    """A circle on the start of a route and a circle on its end."""
    return [circle_at(route[0][:2]), circle_at(route[-1][:2])]


def numbers_in(text: str) -> list[float]:
    return [float(number) for number in re.findall(r"-?\d+(?:\.\d+)?", text)]


def spots_of(line: str) -> list[tuple[float, float]]:
    return [tuple(float(number) for number in pair.split(",")) for pair in line.split()]


# ---------- The part of the route that the map shows ----------


def test_the_map_shows_no_point_inside_a_circle():
    route = east_route()
    circles = both_ends(route)

    (part,) = visible_parts(route, circles)

    for lat, lon in part:
        assert distance_m(lat, lon, *route[0][:2]) > 800
        assert distance_m(lat, lon, *route[-1][:2]) > 800
    # 4000 metres, less 800 at each end.
    assert sum(distance_m(*a, *b) for a, b in zip(part, part[1:], strict=False)) == pytest.approx(2400, abs=45)


def test_a_circle_in_the_middle_cuts_the_route_in_two():
    route = east_route()
    circles = [*both_ends(route), circle_at(move(*START, EAST, 2000), 300)]

    assert len(visible_parts(route, circles)) == 2


def test_a_short_bit_between_two_circles_is_left_off():
    route = east_route()
    # The second circle starts 100 metres after the first one ends.
    circles = [*both_ends(route), circle_at(move(*START, EAST, 1700))]
    assert 100 < MIN_PART_M

    (part,) = visible_parts(route, circles)

    assert distance_m(*part[0], *START) > 2400


# ---------- When there is no map ----------


def test_no_map_with_no_circles():
    assert build_sketch(east_route(), [], NO_TERRAIN) is None


def test_no_map_when_the_start_is_not_hidden():
    route = east_route()

    assert build_sketch(route, [circle_at(route[-1][:2])], NO_TERRAIN) is None


def test_no_map_when_the_end_is_not_hidden():
    route = east_route()

    assert build_sketch(route, [circle_at(route[0][:2])], NO_TERRAIN) is None


def test_no_map_when_all_of_the_route_is_hidden():
    route = east_route(500)

    assert build_sketch(route, both_ends(route), NO_TERRAIN) is None


def test_no_map_for_fewer_than_two_points():
    assert build_sketch([], [circle_at(START)], NO_TERRAIN) is None
    assert build_sketch(east_route(0), [circle_at(START)], NO_TERRAIN) is None


# ---------- The whole route ----------


def test_the_map_shows_the_whole_route_when_it_hides_nothing():
    route = east_route()

    sketch = build_sketch(route, None, NO_TERRAIN)

    assert sketch.ends_hidden is False
    (line,) = sketch.lines
    spots = spots_of(line)
    edge = WIDTH * MARGIN / (1 + 2 * MARGIN)
    assert spots[0] == pytest.approx((edge, sketch.height / 2), abs=0.2)
    assert spots[-1] == pytest.approx((WIDTH - edge, sketch.height / 2), abs=0.2)
    # The line is all 4000 metres of the route, so half a mile is a short bar.
    assert (sketch.scale_percent, sketch.scale_label) == (pytest.approx(16.22, abs=0.01), "1/2 mile")


def test_the_whole_route_needs_no_circles_and_ignores_them():
    route = east_route()

    assert build_sketch(route, None, NO_TERRAIN) != build_sketch(route, both_ends(route), NO_TERRAIN)
    assert build_sketch(route, None, NO_TERRAIN) is not None


def test_a_whole_route_of_100_metres_has_a_map():
    sketch = build_sketch(east_route(100), None, NO_TERRAIN)

    # The map shows 500 metres of ground at the least, so the line is one fifth of its width.
    first, last = spots_of(sketch.lines[0])[0], spots_of(sketch.lines[0])[-1]
    assert last[0] - first[0] == pytest.approx(WIDTH / 5, abs=1)


def test_no_map_for_a_route_that_is_too_short():
    assert build_sketch(walk(START, EAST, 15, step=5), None, NO_TERRAIN) is None


def test_the_sketch_keeps_its_ground_out_of_its_text():
    sketch = build_sketch(east_route(), None, NO_TERRAIN)

    north, west, south, east = sketch.ground
    assert south < START[0] < north
    assert west < START[1] < east
    assert "37." not in repr(sketch)


# ---------- The real map ----------


@pytest.mark.parametrize("metres", [300, 4000, 12000])
def test_the_line_and_the_real_map_agree_on_each_position(metres):
    # The line uses flat ground. The tiles use the Mercator map of the world. On one map the two are the same.
    route = [*walk(START, 0.6, metres), *walk(move(*START, 0.6, metres), 2.2, metres)[1:]]
    frame = frame_for(visible_parts(route, (), 0))
    sketch = build_sketch(route, None, NO_TERRAIN)
    north, west, south, east = sketch.ground
    left, top = world_px(north, west, 15)
    right, bottom = world_px(south, east, 15)

    for lat, lon, *_ in route[::10]:
        x, y = world_px(lat, lon, 15)
        on_the_picture = ((x - left) / (right - left) * WIDTH, (y - top) / (bottom - top) * sketch.height)
        assert frame.spot(lat, lon) == pytest.approx(on_the_picture, abs=1.0)


# ---------- The drawing ----------


def test_the_route_is_one_line_inside_the_frame():
    route = east_route()

    sketch = build_sketch(route, both_ends(route), NO_TERRAIN)

    assert sketch.ends_hidden is True
    assert sketch.width == WIDTH
    # A route with no height of its own gets the widest frame.
    assert sketch.height == WIDTH * LEAST_SHAPE
    (line,) = sketch.lines
    spots = spots_of(line)
    # The route goes east, so the line goes straight across. It leaves a margin on each side.
    edge = WIDTH * MARGIN / (1 + 2 * MARGIN)
    assert spots[0] == pytest.approx((edge, sketch.height / 2), abs=0.2)
    assert spots[-1] == pytest.approx((WIDTH - edge, sketch.height / 2), abs=0.2)


def test_north_is_up():
    route = walk(START, 0, 4000)

    sketch = build_sketch(route, both_ends(route), NO_TERRAIN)

    spots = spots_of(sketch.lines[0])
    assert spots[0][1] > spots[-1][1]
    assert spots[0][0] == pytest.approx(spots[-1][0], abs=0.2)


def test_each_number_of_the_drawing_is_inside_the_drawing(tmp_path):
    # A latitude or a longitude in the drawing would be a number outside it, or a negative number.
    write_tile(tmp_path)
    route = [*walk(START, 1.0, 3000), *walk(move(*START, 1.0, 3000), 2.4, 2500)[1:]]

    sketch = build_sketch(route, both_ends(route), str(tmp_path))

    assert sketch.contours
    for text in [*sketch.lines, *(contour.path for contour in sketch.contours)]:
        pairs = numbers_in(text)
        assert all(0 <= x <= WIDTH for x in pairs[0::2])
        assert all(0 <= y <= sketch.height for y in pairs[1::2])


def test_the_hidden_part_of_a_route_changes_nothing_on_the_map(tmp_path):
    write_tile(tmp_path)
    far_end = move(*START, EAST, 4000)
    shown = walk(move(*START, EAST, 900), EAST, 2200)
    circles = [circle_at(START), circle_at(far_end)]

    # The same visible part. Each route starts and ends somewhere else inside the circles.
    one = [*walk(START, EAST, 700), *shown, *walk(move(*START, EAST, 3300), EAST, 700)]
    other = [
        *walk(move(*START, 0, 600), math.pi, 500),
        *shown,
        *walk(move(*far_end, 4.0, 300), 1.0, 400),
    ]
    assert one[0][:2] != other[0][:2] and one[-1][:2] != other[-1][:2]

    assert build_sketch(one, circles, str(tmp_path)) == build_sketch(other, circles, str(tmp_path))


# ---------- Contour lines ----------


def test_a_flat_slope_gives_straight_contour_lines(tmp_path):
    write_tile(tmp_path)
    route = east_route()

    sketch = build_sketch(route, both_ends(route), str(tmp_path))

    # The ground under the map rises about 55 feet, so 10 feet between lines is the first fit.
    assert sketch.interval_ft == 10
    assert [contour.major for contour in sketch.contours] == [False, True]
    paths = "".join(contour.path for contour in sketch.contours)
    assert 4 <= paths.count("M") <= 7
    # One straight stroke for each line.
    assert paths.count("L") == paths.count("M")


def test_a_map_with_no_terrain_file_has_no_contour_lines():
    route = east_route()

    sketch = build_sketch(route, both_ends(route), NO_TERRAIN)

    assert sketch.contours == ()
    assert sketch.interval_ft is None
    assert sketch.lines


def test_one_hill_is_one_ring():
    grid = [[0, 0, 0], [0, 10, 0], [0, 0, 0]]

    (joins,) = trace(grid, 6).values()
    (ring,) = chains(joins)

    assert len(joins) == 4
    assert len(ring) == 5 and ring[0] == ring[-1]
    # The line at 6 crosses each side six tenths of the way to the top of the hill.
    crossings = sorted(crossing(grid, side, 6) for side in ring[:-1])
    assert [number for spot in crossings for number in spot] == pytest.approx([0.6, 1, 1, 0.6, 1, 1.4, 1.4, 1])


def test_a_slope_is_one_open_line():
    grid = [[1, 1, 1], [7, 7, 7]]

    (joins,) = trace(grid, 4).values()
    (line,) = chains(joins)

    # The line at 4 is half way down, from one edge of the grid to the other.
    assert sorted(crossing(grid, side, 4) for side in line) == [(0, 0.5), (1, 0.5), (2, 0.5)]
    assert {line[0], line[-1]} == {("v", 0, 0), ("v", 2, 0)}


def test_a_line_on_each_multiple_of_the_interval():
    grid = [[0, 0], [25, 25]]

    assert sorted(trace(grid, 10)) == [1, 2]


@pytest.mark.parametrize(
    ("grid", "cut_off"),
    [
        # Low in the middle: the lines cut off the two high corners.
        ([[10, 0], [0, 10]], {frozenset({("h", 0, 0), ("v", 0, 0)}), frozenset({("h", 0, 1), ("v", 1, 0)})}),
        # High in the middle: the lines cut off the two low corners.
        ([[10, 4], [4, 10]], {frozenset({("h", 0, 0), ("v", 1, 0)}), frozenset({("v", 0, 0), ("h", 0, 1)})}),
    ],
)
def test_a_saddle_gives_two_lines_that_do_not_cross(grid, cut_off):
    (joins,) = trace(grid, 6).values()

    assert {frozenset(join) for join in joins} == cut_off
    assert len(chains(joins)) == 2


# ---------- Small pieces ----------


def test_simplify_keeps_a_corner_and_drops_points_on_a_straight_line():
    spots = [(0, 0), (5, 0.1), (10, 0), (10, 5), (10, 10)]

    assert simplify(spots, 1.0) == [(0, 0), (10, 0), (10, 10)]


def test_simplify_keeps_both_ends_of_a_ring():
    ring = [(0, 0), (10, 0), (10, 10), (0, 10), (0, 0)]

    assert simplify(ring, 1.0) == ring


def test_thin_drops_points_that_are_too_close():
    spots = [(0, 0), (0.1, 0), (0.2, 0), (2, 0), (2.1, 0), (4, 0)]

    assert thin(spots, 0.5) == [(0, 0), (2, 0), (4, 0)]


@pytest.mark.parametrize(
    ("width_m", "label", "percent"),
    [
        (2976, "1/2 mile", 27.04),
        (500, "250 ft", 15.24),
        (6000, "1 mile", 26.82),
        # Too narrow for each bar. Use the shortest.
        (100, "250 ft", 76.2),
    ],
)
def test_the_scale_bar_is_the_longest_that_fits(width_m, label, percent):
    assert scale_bar(width_m) == (pytest.approx(percent, abs=0.01), label)
