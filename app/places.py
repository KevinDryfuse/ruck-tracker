"""Hidden places. The map of a route leaves off the ground around each one.

A ruck starts and ends at a place: a house, or a trailhead. A map that shows
the start of a route shows where that place is. So each place gets a circle,
and no map draws a point inside a circle.

The centre of a circle is not the place itself. It is a random distance away.
A reader can find the centre from the maps of many routes. The centre then
does not give the place.

Run `python -m app.places` to give each saved route its circles.
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings
from app.db import make_engine
from app.health import unpack_route
from app.models import HiddenPlace, Route

# The radius of a circle, in metres. About half a mile.
HIDE_RADIUS_M = 800.0
# The centre is this share of the radius away from the place, at the least and at the most.
OFFSET_LEAST = 0.2
OFFSET_MOST = 0.5
# A start or an end needs this much hidden ground between it and the edge of a circle. Metres.
# A new circle gives 400 or more. The gap lets a ruck start down the street and keep the same circle.
EDGE_MARGIN_M = 250.0

EARTH_RADIUS_M = 6_371_000.0

# A circle: the latitude and the longitude of its centre, and its radius in metres.
Circle = tuple[float, float, float]


def distance_m(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    """The distance between two positions, in metres. Good for the length of a ruck."""
    north = math.radians(lat_b - lat_a) * EARTH_RADIUS_M
    east = math.radians(lon_b - lon_a) * EARTH_RADIUS_M * math.cos(math.radians((lat_a + lat_b) / 2))
    return math.hypot(north, east)


def move(lat: float, lon: float, bearing: float, metres: float) -> tuple[float, float]:
    """The position this far from a position. The bearing is in radians, clockwise from north."""
    north = metres * math.cos(bearing)
    east = metres * math.sin(bearing)
    return (
        lat + math.degrees(north / EARTH_RADIUS_M),
        lon + math.degrees(east / (EARTH_RADIUS_M * math.cos(math.radians(lat)))),
    )


def circles_of(places: Sequence[HiddenPlace]) -> tuple[Circle, ...]:
    return tuple((place.center_lat, place.center_lon, place.radius_m) for place in places)


def depth_m(circles: Sequence[Circle], lat: float, lon: float) -> float:
    """How far inside a circle a position is, in metres. Below zero when it is outside each circle."""
    return max(
        (radius - distance_m(lat, lon, center_lat, center_lon) for center_lat, center_lon, radius in circles),
        default=-math.inf,
    )


def is_hidden(circles: Sequence[Circle], lat: float, lon: float) -> bool:
    """True when the position is inside a circle."""
    return depth_m(circles, lat, lon) >= 0


def all_places(session: Session) -> list[HiddenPlace]:
    return list(session.scalars(select(HiddenPlace).order_by(HiddenPlace.id)))


def hide(session: Session, lat: float, lon: float, rng: random.Random) -> bool:
    """Make sure a circle hides this position. Return True when it needed a new circle."""
    if depth_m(circles_of(all_places(session)), lat, lon) >= EDGE_MARGIN_M:
        return False

    bearing = rng.uniform(0, 2 * math.pi)
    away = rng.uniform(OFFSET_LEAST, OFFSET_MOST) * HIDE_RADIUS_M
    center_lat, center_lon = move(lat, lon, bearing, away)
    session.add(HiddenPlace(center_lat=center_lat, center_lon=center_lon, radius_m=HIDE_RADIUS_M))
    return True


def hide_ends(session: Session, points: Sequence, rng: random.Random | None = None) -> int:
    """Hide the start and the end of a route. Return how many new circles it needed."""
    if not points:
        return 0
    # The system makes these numbers. Nobody can work them out from a seed.
    rng = rng or random.SystemRandom()
    first, last = points[0], points[-1]
    return int(hide(session, first[0], first[1], rng)) + int(hide(session, last[0], last[1], rng))


def hide_ends_of_all_routes(session: Session, rng: random.Random | None = None) -> int:
    """Hide the start and the end of each saved route. Return how many new circles it needed."""
    routes = list(session.scalars(select(Route.points).order_by(Route.ruck_id)))
    return sum(hide_ends(session, unpack_route(packed), rng) for packed in routes)


def main() -> None:
    settings = load_settings()
    engine = make_engine(settings.database_url)
    with sessionmaker(engine)() as session:
        added = hide_ends_of_all_routes(session)
        session.commit()
    engine.dispose()
    print(f"Hidden places: {added} new.")


if __name__ == "__main__":
    main()
