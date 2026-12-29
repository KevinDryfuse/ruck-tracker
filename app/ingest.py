"""The import. The phone posts workouts from Apple Health to /ingest/apple-health.

No sign-in page guards this address. A program calls it, not a person.
The program sends a token in the Authorization header instead.
"""

from __future__ import annotations

import hmac
import json
import logging
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.forms import MAX_MILES
from app.gear import pair_for_day
from app.health import BadPayload, BadWorkout, Workout, is_ruck_type, pack_route, parse_workout, read_workouts
from app.models import OUTCOME_RUCK, OUTCOME_SKIPPED, SOURCE_APPLE_HEALTH, HealthWorkout, Route, Ruck
from app.places import hide_ends
from app.terrain import climb_over_terrain
from app.units import miles_to_meters

log = logging.getLogger("ruck.ingest")

router = APIRouter(prefix="/ingest")

# Refuse a larger body. A week of rucks with routes is about 20 MB.
MAX_BODY = 50 * 1024 * 1024
# The same floor as the form.
MIN_MILES = 0.01
# How many problems the answer names.
MAX_PROBLEMS = 5

# One import at a time. Two at once could save the same workout twice.
STORE_LOCK = threading.Lock()


@dataclass
class Tally:
    """What one import did. The phone app shows this answer in its log."""

    received: int = 0
    # New rucks.
    added: int = 0
    # Workouts that an earlier import made into a ruck.
    known: int = 0
    # Workouts that are not rucks.
    skipped: int = 0
    # Workouts the import could not read.
    rejected: int = 0
    problems: list[str] = field(default_factory=list)


def token_is_good(header: str | None, expected: str) -> bool:
    """Check an "Authorization: Bearer <token>" header against the token in the settings."""
    if not header:
        return False
    scheme, _, given = header.strip().partition(" ")
    if scheme.lower() != "bearer":
        return False
    # compare_digest takes the same time for a near miss and a far miss.
    return hmac.compare_digest(given.strip().encode(), expected.encode())


async def read_body(request: Request, limit: int) -> bytes | None:
    """Read the body. Return None when it is larger than the limit."""
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        return None

    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            return None
        chunks.append(chunk)
    return b"".join(chunks)


def why_skip(workout: Workout, types: frozenset[str]) -> str | None:
    """Say why a workout is not a ruck. Return None for a ruck."""
    if not is_ruck_type(workout.name, types):
        return "Not a ruck type"
    if workout.distance_m is None or workout.distance_m < miles_to_meters(MIN_MILES):
        return "No distance"
    if workout.distance_m > miles_to_meters(MAX_MILES):
        return f"More than {MAX_MILES:g} miles"
    return None


def make_route(workout: Workout) -> Route:
    return Route(points=pack_route(workout.route), point_count=len(workout.route))


def add_missing_route(session: Session, workout: Workout) -> bool:
    """Give a saved ruck its route. The watch can send the route after the workout.

    Return True when the ruck got a route.
    """
    if not workout.route:
        return False
    ruck = session.scalar(select(Ruck).where(Ruck.source_id == workout.source_id))
    if ruck is None or ruck.route is not None:
        return False
    ruck.route = make_route(workout)
    hide_ends(session, workout.route)
    return True


def find_climb(workout: Workout, terrain_dir: str) -> tuple[float | None, str | None]:
    """Return the climb in metres, and a note when the import could not work it out."""
    if workout.elevation_gain_m is not None or not workout.route:
        return workout.elevation_gain_m, None

    # Strava sends no climb to Apple Health. Work it out from the ground under the route.
    found = climb_over_terrain(Path(terrain_dir), workout.route)
    if not found.missing:
        return found.climb_m, None

    names = ", ".join(found.missing)
    log.warning("No terrain file %s. The ruck has no climb.", names)
    return None, f"No climb: the terrain file {names} is missing"[:200]


def store_workout(
    session: Session,
    workout: Workout,
    settings: Settings,
    now: datetime,
    tally: Tally,
    source: str = SOURCE_APPLE_HEALTH,
) -> bool:
    """Save one workout. Return True when a ruck or a route is new.

    `source` says where the workout came from. The pull of a past year gives its own.
    """
    seen = session.scalar(select(HealthWorkout).where(HealthWorkout.source_id == workout.source_id))

    if seen is not None and seen.outcome == OUTCOME_RUCK:
        # An earlier import made the ruck. Do not change it, and do not bring it back
        # after a delete. The desk owns the ruck from here.
        seen.last_seen_at = now
        tally.known += 1
        return add_missing_route(session, workout)

    if seen is None:
        seen = HealthWorkout(source_id=workout.source_id)
        session.add(seen)
    seen.name = workout.name or None
    seen.started_at = workout.started_at
    seen.local_date = workout.local_date
    seen.distance_m = workout.distance_m
    seen.last_seen_at = now

    reason = why_skip(workout, settings.ruck_workout_types)
    if reason is not None:
        seen.outcome = OUTCOME_SKIPPED
        seen.note = reason
        tally.skipped += 1
        return False

    climb, climb_note = find_climb(workout, settings.terrain_dir)
    # The record of the workout is not complete yet. Do not let this query save it.
    with session.no_autoflush:
        worn = pair_for_day(session, workout.local_date)
    ruck = Ruck(
        source=source,
        source_id=workout.source_id,
        started_at=workout.started_at,
        local_date=workout.local_date,
        distance_m=workout.distance_m,
        duration_s=workout.duration_s,
        elevation_gain_m=climb,
        pack_weight_lb=settings.assumed_pack_lb,
        shoes_id=worn.id if worn else None,
    )
    if workout.route:
        ruck.route = make_route(workout)
    session.add(ruck)

    seen.outcome = OUTCOME_RUCK
    seen.note = climb_note
    if workout.route:
        # No map may draw the ground around the start or the end of this route.
        hide_ends(session, workout.route)
    tally.added += 1
    return True


def store_workouts(open_session: Callable[[], Session], settings: Settings, raws: list) -> tuple[Tally, bool]:
    """Save each new ruck. Sending the same workouts again changes nothing.

    Return the tally, and True when a ruck or a route is new.
    """
    tally = Tally(received=len(raws))
    changed = False
    now = datetime.now(UTC).replace(tzinfo=None)

    with STORE_LOCK, open_session() as session:
        for raw in raws:
            try:
                workout = parse_workout(raw, settings.tz)
            except BadWorkout as problem:
                tally.rejected += 1
                if len(tally.problems) < MAX_PROBLEMS:
                    tally.problems.append(str(problem))
                continue
            if store_workout(session, workout, settings, now, tally):
                changed = True
        session.commit()

    return tally, changed


def answer(status_code: int, content: dict, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(content, status_code=status_code, headers=headers)


@router.post("/apple-health")
async def apple_health(request: Request) -> JSONResponse:
    state = request.app.state
    settings: Settings = state.settings

    if not settings.ingest_ready:
        return answer(503, {"detail": "The import is not set up."})

    # Check the token before reading the body. A stranger then cannot make the app read 50 MB.
    if not token_is_good(request.headers.get("authorization"), settings.ingest_token):
        log.warning("Refused an import: the token is missing or wrong.")
        return answer(401, {"detail": "The token is missing or wrong."}, {"WWW-Authenticate": "Bearer"})

    body = await read_body(request, MAX_BODY)
    if body is None:
        return answer(413, {"detail": "The export is too large. Turn on Batch Requests in the app."})

    try:
        workouts = read_workouts(await run_in_threadpool(json.loads, body))
    except BadPayload as problem:
        return answer(400, {"detail": str(problem)})
    except (ValueError, RecursionError):
        return answer(400, {"detail": "The body is not JSON."})

    tally, changed = await run_in_threadpool(store_workouts, state.open_session, settings, workouts)
    if changed:
        await run_in_threadpool(state.backups.after_change, state.local_today())
    return answer(200, asdict(tally))
