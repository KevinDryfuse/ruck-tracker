"""Read the workouts that the Health Auto Export app sends.

The app runs on the phone. It reads Apple Health and posts JSON, in its
"Version 2" workout format. This file checks that JSON. It does not use the database.
"""

from __future__ import annotations

import json
import math
import zlib
from dataclasses import dataclass
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from app.units import METERS_PER_FOOT, METERS_PER_MILE

# The app writes a time like "2027-01-01 07:00:00 -0500".
TIME_FORMAT = "%Y-%m-%d %H:%M:%S %z"

METERS_PER_UNIT = {
    "mi": METERS_PER_MILE,
    "km": 1000.0,
    "m": 1.0,
    "ft": METERS_PER_FOOT,
    "yd": 0.9144,
}

MAX_ID = 128
MAX_NAME = 100
# One point each second for 48 hours. A longer route is not a ruck.
MAX_ROUTE_POINTS = 172_800

# A route point: latitude, longitude, altitude in metres, seconds from the start.
RoutePoint = tuple[float, float, float | None, int | None]


class BadPayload(ValueError):
    """The JSON does not hold a list of workouts."""


class BadWorkout(ValueError):
    """One workout has a value the import cannot use."""


@dataclass(frozen=True)
class Workout:
    """One checked workout, in the units the database uses."""

    source_id: str
    name: str
    # The start time in UTC, with no timezone attached.
    started_at: datetime
    local_date: date
    duration_s: int | None
    distance_m: float | None
    elevation_gain_m: float | None
    route: tuple[RoutePoint, ...]


def read_workouts(payload: object) -> list:
    """Find the list of workouts in the JSON. The app puts it at data.workouts."""
    if isinstance(payload, dict):
        data = payload.get("data", payload)
        if isinstance(data, dict):
            workouts = data.get("workouts", [])
            if isinstance(workouts, list):
                return workouts
    raise BadPayload("The JSON has no list of workouts.")


def _number(value: object) -> float | None:
    """Return a real number. Return None for text, true, false, NaN and infinity."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _time(value: object) -> datetime | None:
    """Read a time with its timezone. Return None when it is not one."""
    if not isinstance(value, str):
        return None
    try:
        moment = datetime.strptime(value.strip(), TIME_FORMAT)
    except ValueError:
        try:
            moment = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    if moment.tzinfo is None:
        return None
    return moment


def _meters(value: object, what: str) -> float | None:
    """Read a length like {"qty": 3.5, "units": "mi"}. Return None when it is absent."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise BadWorkout(f"The {what} is not a quantity.")

    qty = _number(value.get("qty"))
    if qty is None:
        return None

    units = value.get("units")
    if units not in METERS_PER_UNIT:
        raise BadWorkout(f"The {what} has a unit the import does not know.")
    return qty * METERS_PER_UNIT[units]


def _route(value: object, start: datetime) -> tuple[RoutePoint, ...]:
    """Read the route points. Drop each point that has no good position."""
    if not isinstance(value, list) or len(value) > MAX_ROUTE_POINTS:
        return ()

    points: list[RoutePoint] = []
    for raw in value:
        if not isinstance(raw, dict):
            continue
        # Version 2 says "latitude". Version 1 says "lat".
        lat = _number(raw.get("latitude", raw.get("lat")))
        lon = _number(raw.get("longitude", raw.get("lon")))
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            continue

        altitude = _number(raw.get("altitude"))
        moment = _time(raw.get("timestamp"))
        points.append(
            (
                round(lat, 6),
                round(lon, 6),
                None if altitude is None else round(altitude, 1),
                None if moment is None else round((moment - start).total_seconds()),
            )
        )
    return tuple(points)


def parse_workout(raw: object, tz: ZoneInfo) -> Workout:
    """Check one workout. Raise BadWorkout when the import cannot use it."""
    if not isinstance(raw, dict):
        raise BadWorkout("A workout is not an object.")

    source_id = raw.get("id")
    if not isinstance(source_id, str) or not source_id.strip() or len(source_id) > MAX_ID:
        raise BadWorkout("A workout has no id. Use export version 2.")

    start = _time(raw.get("start"))
    if start is None:
        raise BadWorkout("A workout has no start time.")

    name = raw.get("name")
    duration = _number(raw.get("duration"))
    climb = _meters(raw.get("elevationUp"), "climb")

    return Workout(
        source_id=source_id.strip(),
        name=name.strip()[:MAX_NAME] if isinstance(name, str) else "",
        started_at=start.astimezone(UTC).replace(tzinfo=None),
        # The same rule as the form: the day on the calendar at home.
        local_date=start.astimezone(tz).date(),
        duration_s=round(duration) if duration is not None and duration > 0 else None,
        distance_m=_meters(raw.get("distance"), "distance"),
        elevation_gain_m=climb if climb is not None and climb >= 0 else None,
        route=_route(raw.get("route"), start),
    )


def is_ruck_type(name: str, types: frozenset[str]) -> bool:
    """True when the workout name has one of the words, like "hiking"."""
    small = name.lower()
    return any(word in small for word in types)


def pack_route(points: tuple[RoutePoint, ...]) -> bytes:
    """Pack the points into small bytes for the database."""
    text = json.dumps(points, separators=(",", ":"))
    return zlib.compress(text.encode("ascii"), level=9)


def unpack_route(packed: bytes) -> list[list]:
    """Undo pack_route."""
    return json.loads(zlib.decompress(packed))
