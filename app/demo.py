"""Fill an empty database with made-up rucks. For the demo and for screenshots.

Run it with `python -m app.demo`. It does nothing to a database that has rucks in it.
"""

from __future__ import annotations

import random
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import load_settings
from app.db import make_engine
from app.models import SOURCE_MANUAL, Ruck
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


def seed(session: Session, year: int, today: date, tz: ZoneInfo) -> int:
    """Add made-up rucks from 1 January up to today. Return how many."""
    rng = random.Random(SEED)
    count = 0
    day = date(year, 1, 1)

    while day <= min(today, date(year, 12, 31)):
        # Rest about one day in five.
        if rng.random() < 0.8:
            weekend = day.weekday() >= 5
            miles = rng.uniform(6.0, 11.0) if weekend and rng.random() < 0.5 else rng.uniform(3.0, 7.0)
            minutes_a_mile = rng.uniform(16.0, 19.0)
            start = time(rng.choice([5, 6, 12, 19, 20, 21, 22]), rng.choice([0, 10, 25, 40, 50]))
            local_start = datetime.combine(day, start, tzinfo=tz)

            session.add(
                Ruck(
                    started_at=local_start.astimezone(UTC).replace(tzinfo=None),
                    local_date=day,
                    distance_m=miles_to_meters(round(miles, 2)),
                    duration_s=round(miles * minutes_a_mile * 60),
                    elevation_gain_m=feet_to_meters(rng.randrange(120, 900, 10)),
                    pack_weight_lb=rng.choice([35.0, 35.0, 40.0, 45.0]),
                    title=rng.choice(TITLES),
                    log_entry=rng.choice(ENTRIES),
                    source=SOURCE_MANUAL,
                )
            )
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
        added = seed(session, settings.goal_year, today, settings.tz)
        print(f"Added {added} made-up rucks.")


if __name__ == "__main__":
    main()
