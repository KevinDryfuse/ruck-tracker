"""Fill an empty database with made-up rucks, routes and gear. For the demo and for screenshots.

Run it with `python -m app.demo`. It does nothing to a database that has rucks in it.

Some rucks get pictures. Each picture is a drawing that this file makes: a sky, a sun and three ridges.
It is not a photo, and it shows no real place.
"""

from __future__ import annotations

import math
import random
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from PIL import Image, ImageDraw

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings
from app.db import make_engine
from app.health import pack_route
from app.models import KIND_OTHER, KIND_PACK, KIND_SHOES, SOURCE_MANUAL, Gear, Photo, Route, Ruck
from app.photos import SMALL_EDGE, large_file, small_file, write_jpeg
from app.places import hide_ends, move
from app.units import feet_to_meters, miles_to_meters

TITLES = [
    "Night loop",
    "Ridge loop",
    "River out and back",
    "Hill repeats",
    "Park loop",
    "The long way round",
    "Rail trail",
    "Lunch lap",
    None,
    None,
]

ENTRIES = [
    "Cold and clear. Nobody else out.",
    "Legs were heavy for the first mile and fine after that.",
    "Added five pounds to the pack. Felt every one of them on the hill.",
    "Rain the whole way. Dry socks at the end were the best part.",
    "Saw two deer and one very confused raccoon.",
    "Short one before work.",
    "Took the long way round because the weather was too good not to.",
    "Fog on the river. Could not see the far bank.\n\nGood night for it.",
    None,
    None,
    None,
]

# The same number each time, so the demo looks the same each time.
SEED = 1500

# Each made-up route starts here: near Big Bone Lick State Park in Kentucky. Nobody lives at this spot.
TRAILHEAD = (38.8845, -84.7527)
# The points of one made-up route.
LOOP_POINTS = 240
# About one made-up route in three has its map on the page of its ruck.
SHARED_SHARE = 0.35

# About one made-up ruck in three has pictures.
PICTURE_SHARE = 0.35
# How many pictures such a ruck gets.
PICTURE_COUNTS = [1, 1, 2, 3, 6]
PICTURE_SIZE = (960, 720)
CAPTIONS = ["First light.", "The hill.", "Fog on the river.", "Halfway.", "Nobody else out.", None, None, None]
# The skies of the pictures: the colour at the top, the colour at the ridges, and the colour of the sun.
SKIES = [
    ((24, 32, 58), (88, 74, 110), (240, 236, 214)),
    ((96, 128, 168), (244, 196, 150), (255, 232, 180)),
    ((120, 170, 210), (214, 232, 236), (255, 250, 225)),
    ((70, 60, 110), (232, 128, 80), (255, 208, 140)),
    ((150, 156, 160), (206, 208, 204), (232, 232, 226)),
]
# The ridges, from the far one to the near one.
RIDGES = [(61, 95, 70), (36, 64, 47), (42, 37, 29)]


def loop_route(miles: float, rng: random.Random) -> tuple:
    """Make up a loop of about this many miles. It starts and ends at the trailhead."""
    radius = miles_to_meters(miles) / (2 * math.pi)
    # The bearing from the trailhead to the middle of the loop.
    out = rng.uniform(0, 2 * math.pi)
    middle = move(*TRAILHEAD, out, radius)
    # Bends in the loop. Each one is zero at the trailhead, so the loop closes.
    bends = [(wave, rng.uniform(0.03, 0.11)) for wave in (2, 3, 5)]

    points = []
    for index in range(LOOP_POINTS + 1):
        turn = 2 * math.pi * index / LOOP_POINTS
        stretch = 1 + sum(size * math.sin(wave * turn) for wave, size in bends)
        lat, lon = move(*middle, out + math.pi + turn, radius * stretch)
        # No altitude and no time, the same as a route from Strava.
        points.append((round(lat, 6), round(lon, 6), 0.0, 0))
    return tuple(points)


def seed_gear(session: Session, year: int, today: date) -> tuple[Gear, Gear | None, date]:
    """Add made-up gear. Return the first pair, the second pair, and the first day of the second pair."""
    swap = date(year, 3, 20)
    first = Gear(
        kind=KIND_SHOES,
        name="Trail shoes, first pair",
        note="Flat, wide and worn smooth.",
        started_on=date(year - 1, 9, 1),
        start_miles=180.0,
        life_miles=600.0,
        worn_now=today < swap,
    )
    second = None
    if today >= swap:
        first.retired_on = swap - timedelta(days=1)
        second = Gear(
            kind=KIND_SHOES,
            name="Trail shoes, second pair",
            note="The same shoe again. No reason to change it.",
            started_on=swap,
            life_miles=600.0,
            worn_now=True,
        )
        session.add(second)
    session.add_all(
        [
            first,
            Gear(kind=KIND_PACK, name="The pack", note="Twenty litres, and no frame.", weight_lb=4.5),
            Gear(kind=KIND_OTHER, name="Steel plate", note="Most of the weight.", weight_lb=30.0),
            Gear(kind=KIND_OTHER, name="Headlamp", note="Most of these miles are in the dark."),
        ]
    )
    # Each pair needs its id before a ruck can have it.
    session.flush()
    return first, second, swap


def landscape(rng: random.Random) -> Image.Image:
    """Draw one made-up picture: a sky, a sun and three ridges."""
    width, height = PICTURE_SIZE
    top, low, sun = rng.choice(SKIES)
    # Two pixels, one on top of the other. Stretch them to make the sky go from one colour to the other.
    sky = Image.new("RGB", (1, 2))
    sky.putpixel((0, 0), top)
    sky.putpixel((0, 1), low)
    picture = sky.resize((width, height), Image.Resampling.BILINEAR)

    draw = ImageDraw.Draw(picture)
    x, y, radius = rng.randrange(120, width - 120), rng.randrange(90, 330), rng.randrange(30, 64)
    draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=sun)

    for depth, colour in enumerate(RIDGES):
        level = height * (0.52 + 0.16 * depth)
        edge = [(0, height), (0, level + rng.uniform(-50, 50))]
        x = 0
        while x < width:
            x += rng.randrange(70, 190)
            edge.append((x, level + rng.uniform(-60, 60)))
        edge.append((width, height))
        # A far ridge takes more of the colour of the sky.
        haze = 0.5 - 0.22 * depth
        fill = tuple(round(part * (1 - haze) + air * haze) for part, air in zip(colour, low, strict=True))
        draw.polygon(edge, fill=fill)
    return picture


def made_up_photos(rng: random.Random, folder: Path) -> list[Photo]:
    """Make the pictures of one ruck, and their files."""
    photos = []
    for position in range(rng.choice(PICTURE_COUNTS)):
        name = f"{rng.getrandbits(128):032x}"
        picture = landscape(rng)
        width, height = write_jpeg(picture, folder / large_file(name), max(PICTURE_SIZE), 86, None)
        write_jpeg(picture, folder / small_file(name), SMALL_EDGE, 80, None)
        photos.append(Photo(name=name, width=width, height=height, caption=rng.choice(CAPTIONS), position=position))
    return photos


def seed(session: Session, year: int, today: date, tz: ZoneInfo, photo_dir: Path | None = None) -> int:
    """Add made-up rucks from 1 January up to today, and gear with them. Return how many rucks.

    With a photo folder, some rucks get made-up pictures.
    """
    rng = random.Random(SEED)
    # The routes have their own numbers. The rucks then stay the same as before the demo had routes.
    route_rng = random.Random(SEED + 1)
    # The pictures have their own numbers too.
    picture_rng = random.Random(SEED + 2)
    if photo_dir is not None:
        photo_dir.mkdir(parents=True, exist_ok=True)
    count = 0
    day = date(year, 1, 1)
    if today < day:
        return 0
    first, second, swap = seed_gear(session, year, today)

    while day <= min(today, date(year, 12, 31)):
        # Rest about one day in five.
        if rng.random() < 0.8:
            weekend = day.weekday() >= 5
            miles = rng.uniform(6.0, 11.0) if weekend and rng.random() < 0.5 else rng.uniform(3.0, 7.0)
            minutes_a_mile = rng.uniform(16.0, 19.0)
            start = time(rng.choice([5, 6, 12, 19, 20, 21, 22]), rng.choice([0, 10, 25, 40, 50]))
            local_start = datetime.combine(day, start, tzinfo=tz)

            ruck = Ruck(
                started_at=local_start.astimezone(UTC).replace(tzinfo=None),
                local_date=day,
                distance_m=miles_to_meters(round(miles, 2)),
                duration_s=round(miles * minutes_a_mile * 60),
                elevation_gain_m=feet_to_meters(rng.randrange(120, 900, 10)),
                pack_weight_lb=rng.choice([35.0, 35.0, 40.0, 45.0]),
                shoes_id=second.id if second is not None and day >= swap else first.id,
                title=rng.choice(TITLES),
                log_entry=rng.choice(ENTRIES),
                source=SOURCE_MANUAL,
            )
            points = loop_route(round(miles, 2), route_rng)
            ruck.route = Route(
                points=pack_route(points),
                point_count=len(points),
                shared=route_rng.random() < SHARED_SHARE,
            )
            if photo_dir is not None and picture_rng.random() < PICTURE_SHARE:
                ruck.photos = made_up_photos(picture_rng, photo_dir)
            session.add(ruck)
            hide_ends(session, points, route_rng)
            count += 1
        day += timedelta(days=1)

    session.commit()
    return count


def main() -> None:
    settings = load_settings()
    engine = make_engine(settings.database_url)
    today = settings.today_override or datetime.now(settings.tz).date()

    with sessionmaker(engine)() as session:
        existing = session.scalar(select(func.count()).select_from(Ruck))
        if existing:
            print(f"The database has {existing} rucks. Nothing added.")
            return
        added = seed(session, settings.goal_year, today, settings.tz, Path(settings.photo_dir))
        print(f"Added {added} made-up rucks.")


if __name__ == "__main__":
    main()
