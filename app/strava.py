"""Pull the rucks of one past year from the Strava API.

New rucks come from Apple Health. This script is for history only.
Run it in the container:

    python -m app.strava 2025

It saves each ruck the same way the import does: the same fields, the same rules.
It prints counts only.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from app import rucks
from app.backup import Backups, database_file
from app.config import Settings, load_settings
from app.db import make_engine
from app.health import MAX_ROUTE_POINTS, RoutePoint, Workout
from app.ingest import Tally, store_workout
from app.models import OUTCOME_RUCK, SOURCE_APPLE_HEALTH, SOURCE_STRAVA, HealthWorkout, Ruck

API = "https://www.strava.com/api/v3"
TOKEN_URL = "https://www.strava.com/oauth/token"
TIMEOUT_S = 30

PAGE_SIZE = 200
# Stop a list that never ends.
MAX_PAGES = 50

# Strava counts the requests of each 15 minutes. A new count starts at 0, 15, 30 and 45 past the hour.
WINDOW_S = 15 * 60
# Wait this long after a new count starts. The two clocks can differ.
WINDOW_MARGIN_S = 10
# Stop this many requests short of a limit.
SPARE = 3

# Strava calls a ruck a hike.
RUCK_SPORT = "Hike"
# The name Apple Health gives the same workout. The import knows a ruck by it.
WORKOUT_NAME = "Hiking"

# How long the ruck took. Strava has two numbers for it.
TIME_KEYS = {"elapsed": "elapsed_time", "moving": "moving_time"}

# Strava can give a new refresh token. The script keeps it in this file, next to the database.
TOKEN_FILE = "refresh_token.txt"

# Two records of one ruck start within this many seconds.
SAME_START_S = 120


class StravaRefused(RuntimeError):
    """Strava did not give what the script asked for. The message has no secret in it."""


class DayLimit(StravaRefused):
    """The requests of this day are used up."""


@dataclass(frozen=True)
class Reply:
    status: int
    # Each name is in small letters.
    headers: dict[str, str]
    body: bytes


def send(request: urllib.request.Request) -> Reply:
    """Send one request. Return the answer, also when Strava refuses."""
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:  # noqa: S310
            headers = {name.lower(): value for name, value in response.headers.items()}
            return Reply(response.status, headers, response.read())
    except urllib.error.HTTPError as error:
        headers = {name.lower(): value for name, value in error.headers.items()}
        return Reply(error.code, headers, error.read())


def read_pair(text: str | None) -> tuple[int, int] | None:
    """Read a header like "12,345": the count of 15 minutes, then the count of the day."""
    parts = (text or "").split(",")
    if len(parts) != 2:
        return None
    try:
        return int(parts[0]), int(parts[1])
    except ValueError:
        return None


class Strava:
    """Talk to the Strava API. Keep under its limits."""

    def __init__(
        self,
        client_id: str,
        client_secret: str,
        refresh_token: str,
        *,
        token_file: Path | None = None,
        send: Callable[[urllib.request.Request], Reply] = send,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.time,
        say: Callable[[str], None] = print,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.refresh_token = refresh_token
        self.token_file = token_file
        self.send = send
        self.sleep = sleep
        self.clock = clock
        self.say = say
        self.access_token = ""
        self.day_is_spent = False

        if token_file is not None and token_file.is_file():
            # A token in the file is newer than the token in the settings.
            saved = token_file.read_text(encoding="ascii").strip()
            if saved:
                self.refresh_token = saved

    def sign_in(self) -> None:
        """Trade the refresh token for an access token."""
        form = urllib.parse.urlencode(
            {
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": self.refresh_token,
            }
        ).encode()
        reply = self.send(urllib.request.Request(TOKEN_URL, data=form, method="POST"))  # noqa: S310
        if reply.status != 200:
            raise StravaRefused(f"Strava refused the keys. It answered {reply.status}.")

        tokens = json.loads(reply.body)
        self.access_token = tokens["access_token"]
        newer = tokens.get("refresh_token")
        if newer and newer != self.refresh_token:
            # The old token stops working. Keep the new one.
            self.refresh_token = newer
            if self.token_file is not None:
                self.token_file.parent.mkdir(parents=True, exist_ok=True)
                self.token_file.write_text(newer, encoding="ascii")

    def get(self, path: str, what: str, **params: object) -> object | None:
        """Ask for JSON. Return None when Strava has no such thing.

        `what` names the thing in an error message.
        """
        if self.day_is_spent:
            raise DayLimit("Strava allows no more requests today. Run the pull again tomorrow.")

        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        signed_in_again = False
        while True:
            request = urllib.request.Request(url, headers={"Authorization": f"Bearer {self.access_token}"})  # noqa: S310
            reply = self.send(request)

            if reply.status == 401 and not signed_in_again:
                # The access token lasts 6 hours. Get a new one.
                self.sign_in()
                signed_in_again = True
                continue

            if reply.status == 429:
                self.note_usage(reply.headers)
                if self.day_is_spent:
                    raise DayLimit("Strava allows no more requests today. Run the pull again tomorrow.")
                self.wait_for_window()
                continue

            if reply.status == 404:
                return None
            if reply.status != 200:
                raise StravaRefused(f"Strava answered {reply.status} for {what}.")

            if self.note_usage(reply.headers):
                self.wait_for_window()
            return json.loads(reply.body)

    def note_usage(self, headers: dict[str, str]) -> bool:
        """Read the counts in an answer. Return True when the 15 minutes are almost used up."""
        usage = read_pair(headers.get("x-readratelimit-usage")) or read_pair(headers.get("x-ratelimit-usage"))
        limit = read_pair(headers.get("x-readratelimit-limit")) or read_pair(headers.get("x-ratelimit-limit"))
        if usage is None or limit is None:
            return False
        if usage[1] >= limit[1] - SPARE:
            self.day_is_spent = True
        return usage[0] >= limit[0] - SPARE

    def wait_for_window(self) -> None:
        """Sleep until Strava starts a new count."""
        seconds = WINDOW_S - self.clock() % WINDOW_S + WINDOW_MARGIN_S
        self.say(f"Strava allows no more requests for now. Waiting {round(seconds / 60)} minutes.")
        self.sleep(seconds)


# ---------- Read what Strava gives ----------


def start_of(activity: dict) -> datetime | None:
    """The start of an activity, with its timezone. Strava writes "2025-01-05T23:32:10Z"."""
    text = activity.get("start_date")
    if not isinstance(text, str):
        return None
    try:
        start = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return start if start.tzinfo is not None else None


def is_ruck(activity: dict) -> bool:
    return RUCK_SPORT in (activity.get("sport_type"), activity.get("type"))


def source_id_of(activity: dict) -> str | None:
    number = activity.get("id")
    if isinstance(number, bool) or not isinstance(number, int):
        return None
    return f"strava-{number}"


def has_route(activity: dict) -> bool:
    """True when the activity was recorded with GPS."""
    drawn = activity.get("map")
    return bool(activity.get("start_latlng")) or bool(isinstance(drawn, dict) and drawn.get("summary_polyline"))


def number_of(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def read_route(streams: object) -> tuple[RoutePoint, ...]:
    """Read the positions of a route. Strava gives each as [latitude, longitude].

    Apple Health gets positions only from Strava: no altitude and no time. Keep the same.
    """
    if not isinstance(streams, dict):
        return ()
    stream = streams.get("latlng")
    pairs = stream.get("data") if isinstance(stream, dict) else None
    if not isinstance(pairs, list) or len(pairs) > MAX_ROUTE_POINTS:
        return ()

    points: list[RoutePoint] = []
    for pair in pairs:
        if not isinstance(pair, list) or len(pair) != 2:
            continue
        lat, lon = number_of(pair[0]), number_of(pair[1])
        if lat is None or lon is None or abs(lat) > 90 or abs(lon) > 180:
            continue
        points.append((round(lat, 6), round(lon, 6), None, None))
    return tuple(points)


def to_workout(activity: dict, route: tuple[RoutePoint, ...], tz: ZoneInfo, time_key: str) -> Workout | None:
    """Make the record the import saves. Return None when the activity has no id or no start."""
    source_id = source_id_of(activity)
    start = start_of(activity)
    if source_id is None or start is None:
        return None

    duration = number_of(activity.get(time_key)) or number_of(activity.get("elapsed_time"))
    return Workout(
        source_id=source_id,
        name=WORKOUT_NAME,
        started_at=start.astimezone(UTC).replace(tzinfo=None),
        # The same rule as the import: the day on the calendar at home.
        local_date=start.astimezone(tz).date(),
        duration_s=round(duration) if duration is not None and duration > 0 else None,
        distance_m=number_of(activity.get("distance")),
        # Apple Health gets no climb from Strava. The import works it out from the ground. Do the same.
        elevation_gain_m=None,
        route=route,
    )


def year_window(year: int, tz: ZoneInfo) -> tuple[int, int]:
    """The times to ask Strava for. One day wider than the year on each side."""
    first = datetime(year, 1, 1, tzinfo=tz) - timedelta(days=1)
    last = datetime(year + 1, 1, 1, tzinfo=tz) + timedelta(days=1)
    return int(first.timestamp()), int(last.timestamp())


def list_activities(strava: Strava, after: int, before: int) -> list[dict]:
    """Get each activity between two times."""
    found: list[dict] = []
    for page in range(1, MAX_PAGES + 1):
        batch = strava.get(
            "/athlete/activities", "the list of activities", after=after, before=before, page=page, per_page=PAGE_SIZE
        )
        if not isinstance(batch, list) or not batch:
            break
        found.extend(item for item in batch if isinstance(item, dict))
    return found


def rucks_of_year(activities: list[dict], year: int, tz: ZoneInfo) -> list[dict]:
    """Keep the hikes that started in the year, on the calendar at home. Oldest first."""
    chosen = []
    for activity in activities:
        start = start_of(activity)
        if start is None or not is_ruck(activity) or source_id_of(activity) is None:
            continue
        if start.astimezone(tz).year == year:
            chosen.append(activity)
    return sorted(chosen, key=start_of)


# ---------- Save the rucks ----------


@dataclass
class Report:
    """What one pull did."""

    listed: int = 0
    hikes: int = 0
    added: int = 0
    # Rucks the app has from an earlier pull or from Apple Health.
    known: int = 0
    skipped: int = 0
    no_route: int = 0
    no_climb: int = 0
    # Why the pull stopped early. Empty when it finished.
    stopped: str = ""


def naive_utc(moment: datetime) -> datetime:
    return moment.astimezone(UTC).replace(tzinfo=None)


def is_known(session: Session, source_id: str, start: datetime) -> bool:
    """True when the app has this ruck: from an earlier pull, or from Apple Health."""
    seen = session.scalar(select(HealthWorkout).where(HealthWorkout.source_id == source_id))
    if seen is not None and seen.outcome == OUTCOME_RUCK:
        return True

    near = timedelta(seconds=SAME_START_S)
    began = naive_utc(start)
    other = session.scalar(
        select(Ruck.id).where(Ruck.started_at.between(began - near, began + near), Ruck.source_id != source_id).limit(1)
    )
    return other is not None


def pull_year(
    open_session: Callable[[], Session],
    settings: Settings,
    strava: Strava,
    year: int,
    *,
    time_key: str = TIME_KEYS["elapsed"],
    dry_run: bool = False,
) -> Report:
    """Save each hike of the year as a ruck. A second pull adds only what is new."""
    report = Report()
    after, before = year_window(year, settings.tz)
    activities = list_activities(strava, after, before)
    hikes = rucks_of_year(activities, year, settings.tz)
    report.listed = len(activities)
    report.hikes = len(hikes)
    if dry_run:
        return report

    now = naive_utc(datetime.now(UTC))
    for activity in hikes:
        source_id = source_id_of(activity)
        with open_session() as session:
            if is_known(session, source_id, start_of(activity)):
                report.known += 1
                continue

        route: tuple[RoutePoint, ...] = ()
        if has_route(activity):
            try:
                streams = strava.get(
                    f"/activities/{activity['id']}/streams", "a route", keys="latlng", key_by_type="true"
                )
            except DayLimit as stop:
                report.stopped = str(stop)
                break
            route = read_route(streams)

        workout = to_workout(activity, route, settings.tz, time_key)
        tally = Tally()
        # One ruck for each commit. A pull that stops keeps what it saved.
        with open_session() as session:
            store_workout(session, workout, settings, now, tally, source=SOURCE_STRAVA)
            session.commit()
            climb = session.scalar(select(Ruck.elevation_gain_m).where(Ruck.source_id == source_id))

        report.added += tally.added
        report.skipped += tally.skipped
        if tally.added:
            report.no_route += 0 if route else 1
            report.no_climb += 1 if climb is None else 0
    return report


# ---------- Check the pull against the import ----------


@dataclass
class Match:
    """How the Strava numbers compare with the numbers Apple Health gave for the same rucks."""

    rucks: int = 0
    found: int = 0
    same_distance: int = 0
    same_elapsed: int = 0
    same_moving: int = 0


def compare(open_session: Callable[[], Session], settings: Settings, strava: Strava) -> Match:
    """Find each ruck from Apple Health in Strava. Count the numbers that agree."""
    match = Match()
    with open_session() as session:
        saved = list(session.scalars(select(Ruck).where(Ruck.source == SOURCE_APPLE_HEALTH)))
        match.rucks = len(saved)

        for ruck in saved:
            began = int(ruck.started_at.replace(tzinfo=UTC).timestamp())
            near = list_activities(strava, began - SAME_START_S, began + SAME_START_S)
            if not near:
                continue
            activity = near[0]
            match.found += 1

            distance = number_of(activity.get("distance"))
            if distance is not None and abs(distance - ruck.distance_m) <= max(1.0, 0.001 * ruck.distance_m):
                match.same_distance += 1
            for name, key in TIME_KEYS.items():
                seconds = number_of(activity.get(key))
                if seconds is not None and ruck.duration_s is not None and abs(seconds - ruck.duration_s) <= 2:
                    if name == "elapsed":
                        match.same_elapsed += 1
                    else:
                        match.same_moving += 1
    return match


# ---------- The command ----------


def main(names: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.strava", description="Pull the rucks of one past year from Strava.")
    parser.add_argument("year", type=int, nargs="?", help="the year to pull, like 2025")
    parser.add_argument("--dry-run", action="store_true", help="count the hikes and save nothing")
    parser.add_argument("--time", choices=sorted(TIME_KEYS), default="elapsed", help="which Strava time is the time of a ruck")
    parser.add_argument("--compare", action="store_true", help="compare Strava with the rucks from Apple Health and save nothing")
    args = parser.parse_args(names)
    if args.year is None and not args.compare:
        parser.error("give a year, like 2025")

    settings = load_settings()
    if not settings.strava_ready:
        print("Set STRAVA_CLIENT_ID, STRAVA_CLIENT_SECRET and STRAVA_REFRESH_TOKEN in .env.")
        return 1

    database = database_file(settings.database_url)
    strava = Strava(
        settings.strava_client_id,
        settings.strava_client_secret,
        settings.strava_refresh_token,
        token_file=database.parent / TOKEN_FILE if database else None,
    )
    engine = make_engine(settings.database_url)
    open_session = sessionmaker(engine)

    try:
        strava.sign_in()
        if args.compare:
            match = compare(open_session, settings, strava)
            print(
                f"Rucks from Apple Health: {match.rucks}. Found in Strava: {match.found}. "
                f"Same distance: {match.same_distance}. Same as elapsed time: {match.same_elapsed}. "
                f"Same as moving time: {match.same_moving}."
            )
            return 0
        report = pull_year(open_session, settings, strava, args.year, time_key=TIME_KEYS[args.time], dry_run=args.dry_run)
    except StravaRefused as problem:
        print(problem)
        return 1
    finally:
        engine.dispose()

    print(f"Activities listed: {report.listed}. Hikes in {args.year}: {report.hikes}.")
    if args.dry_run:
        return 0

    print(
        f"New rucks: {report.added}. Known: {report.known}. Skipped: {report.skipped}. "
        f"With no route: {report.no_route}. With no climb: {report.no_climb}."
    )
    if report.added:
        backups = Backups(database, Path(settings.backup_dir), Path(settings.photo_dir), Path(settings.tile_dir))
        backups.after_change(datetime.now(settings.tz).date())

    engine = make_engine(settings.database_url)
    with sessionmaker(engine)() as session:
        count = len(rucks.rucks_in_year(session, args.year))
        miles = rucks.miles_in_year(session, args.year)
    engine.dispose()
    print(f"{args.year} now has {count} rucks and {miles:,.1f} miles.")

    if report.stopped:
        print(report.stopped)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
