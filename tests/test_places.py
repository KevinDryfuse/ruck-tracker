"""Hidden places: the circles that no map draws inside."""

import math
import random
from datetime import date

import pytest
from sqlalchemy import func, select

from app import places
from app.health import pack_route
from app.models import HiddenPlace, Route
from app.places import (
    EDGE_MARGIN_M,
    HIDE_RADIUS_M,
    OFFSET_LEAST,
    OFFSET_MOST,
    all_places,
    circles_of,
    depth_m,
    distance_m,
    hide,
    hide_ends,
    hide_ends_of_all_routes,
    is_hidden,
    move,
)

HOME = (37.5123, -122.4877)
EAST = math.pi / 2


def walk(start: tuple[float, float], bearing: float, metres: float, step: float = 20.0) -> list[tuple]:
    """A straight route with one point each `step` metres. No altitude, like a route from Strava."""
    count = round(metres / step)
    return [(*move(*start, bearing, step * index), 0.0, 0) for index in range(count + 1)]


def place_count(session) -> int:
    return session.scalar(select(func.count()).select_from(HiddenPlace))


@pytest.fixture
def session(make_app):
    with make_app().state.open_session() as session:
        yield session


# ---------- Distances ----------


def test_one_degree_of_latitude_is_about_111_kilometres():
    assert distance_m(37.0, -122.0, 38.0, -122.0) == pytest.approx(111_195, rel=1e-3)


@pytest.mark.parametrize("bearing", [0, 1, EAST, math.pi, 4, 5.5])
def test_move_goes_the_distance_it_is_told(bearing):
    there = move(*HOME, bearing, 500)

    assert distance_m(*HOME, *there) == pytest.approx(500, rel=1e-3)


def test_move_goes_north_for_bearing_zero_and_east_for_a_quarter_turn():
    north = move(*HOME, 0, 500)
    east = move(*HOME, EAST, 500)

    assert north[0] > HOME[0] and north[1] == pytest.approx(HOME[1])
    assert east[1] > HOME[1] and east[0] == pytest.approx(HOME[0])


# ---------- Inside and outside ----------


def test_a_position_is_hidden_inside_a_circle_and_not_outside():
    circles = [(*HOME, 800.0)]

    assert is_hidden(circles, *move(*HOME, 1, 790))
    assert not is_hidden(circles, *move(*HOME, 1, 810))
    assert depth_m(circles, *HOME) == pytest.approx(800)


def test_nothing_is_hidden_with_no_circles():
    assert not is_hidden([], *HOME)
    assert depth_m([], *HOME) == -math.inf


# ---------- A new circle ----------


@pytest.mark.parametrize("seed", range(40))
def test_a_circle_hides_its_place_and_its_centre_is_not_the_place(session, seed):
    assert hide(session, *HOME, random.Random(seed))

    (circle,) = circles_of(all_places(session))
    off_centre = distance_m(*HOME, circle[0], circle[1])
    # The centre is away from the place, so the centre does not give the place.
    assert off_centre >= OFFSET_LEAST * HIDE_RADIUS_M - 1
    # The place is deep inside the circle.
    assert off_centre <= OFFSET_MOST * HIDE_RADIUS_M + 1
    assert depth_m([circle], *HOME) >= HIDE_RADIUS_M * (1 - OFFSET_MOST) - 1


def test_a_place_gets_one_circle_and_keeps_it(session):
    rng = random.Random(1)

    assert hide(session, *HOME, rng)
    first = circles_of(all_places(session))
    assert not hide(session, *HOME, rng)
    # A start a few doors down is the same place.
    assert not hide(session, *move(*HOME, 2, 60), rng)

    assert circles_of(all_places(session)) == first


def test_a_place_far_away_gets_its_own_circle(session):
    rng = random.Random(1)

    assert hide(session, *HOME, rng)
    assert hide(session, *move(*HOME, 1, 5000), rng)

    assert place_count(session) == 2


def test_a_position_near_the_edge_of_a_circle_gets_its_own_circle(session):
    rng = random.Random(1)
    hide(session, *HOME, rng)
    (circle,) = circles_of(all_places(session))
    # Inside the circle, with less hidden ground around it than a start needs.
    near_edge = move(circle[0], circle[1], 1, HIDE_RADIUS_M - EDGE_MARGIN_M / 2)

    assert is_hidden([circle], *near_edge)
    assert hide(session, *near_edge, rng)
    assert depth_m(circles_of(all_places(session)), *near_edge) >= EDGE_MARGIN_M


# ---------- The ends of a route ----------


def test_a_loop_needs_one_circle_and_a_one_way_route_needs_two(session):
    there_and_back = [*walk(HOME, EAST, 2000), *reversed(walk(HOME, EAST, 2000))]
    assert hide_ends(session, there_and_back, random.Random(1)) == 1

    far = move(*HOME, 0, 20_000)
    assert hide_ends(session, walk(far, EAST, 5000), random.Random(2)) == 2

    assert place_count(session) == 3


def test_both_ends_of_a_route_are_hidden(session):
    route = walk(HOME, EAST, 5000)

    hide_ends(session, route)

    circles = circles_of(all_places(session))
    assert depth_m(circles, route[0][0], route[0][1]) >= EDGE_MARGIN_M
    assert depth_m(circles, route[-1][0], route[-1][1]) >= EDGE_MARGIN_M


def test_a_route_with_no_points_needs_no_circle(session):
    assert hide_ends(session, []) == 0
    assert place_count(session) == 0


def test_each_saved_route_gets_its_circles_once(make_app, add_ruck):
    app = make_app()
    route = walk(HOME, EAST, 5000)
    ruck_id = add_ruck(app, date(2027, 1, 2), 3.1)
    with app.state.open_session() as session:
        session.add(Route(ruck_id=ruck_id, points=pack_route(tuple(route)), point_count=len(route)))
        session.commit()

        assert hide_ends_of_all_routes(session) == 2
        assert hide_ends_of_all_routes(session) == 0
        circles = circles_of(all_places(session))

    assert is_hidden(circles, route[0][0], route[0][1])
    assert is_hidden(circles, route[-1][0], route[-1][1])


def test_the_command_hides_each_saved_route(make_app, add_ruck, monkeypatch, capsys):
    app = make_app()
    route = walk(HOME, EAST, 5000)
    ruck_id = add_ruck(app, date(2027, 1, 2), 3.1)
    with app.state.open_session() as session:
        session.add(Route(ruck_id=ruck_id, points=pack_route(tuple(route)), point_count=len(route)))
        session.commit()
    monkeypatch.setenv("DATABASE_URL", app.state.settings.database_url)

    places.main()
    places.main()

    assert capsys.readouterr().out.splitlines() == ["Hidden places: 2 new.", "Hidden places: 0 new."]
    with app.state.open_session() as session:
        assert place_count(session) == 2
