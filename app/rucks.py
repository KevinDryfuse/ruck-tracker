"""Questions the pages ask about rucks."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from sqlalchemy import func, select, tuple_
from sqlalchemy.orm import Session

from app.models import HealthWorkout, Ruck
from app.units import meters_to_miles

# Newest first. The id settles two rucks that start at the same moment.
NEWEST_FIRST = (Ruck.local_date.desc(), Ruck.started_at.desc(), Ruck.id.desc())
OLDEST_FIRST = (Ruck.local_date.asc(), Ruck.started_at.asc(), Ruck.id.asc())


@dataclass(frozen=True)
class Month:
    first_day: date
    rucks: list[Ruck]

    @property
    def miles(self) -> float:
        return sum(ruck.miles for ruck in self.rucks)


def in_year(year: int):
    return Ruck.local_date.between(date(year, 1, 1), date(year, 12, 31))


def miles_in_year(session: Session, year: int) -> float:
    """Add up the miles of each ruck that started in the given year."""
    total_m = session.scalar(select(func.coalesce(func.sum(Ruck.distance_m), 0.0)).where(in_year(year)))
    return meters_to_miles(total_m or 0.0)


def recent_rucks(session: Session, limit: int = 5, since: date | None = None) -> list[Ruck]:
    """Return the newest rucks. `since` leaves out each ruck before that day."""
    query = select(Ruck).order_by(*NEWEST_FIRST).limit(limit)
    if since is not None:
        query = query.where(Ruck.local_date >= since)
    return list(session.scalars(query))


def rucks_in_year(session: Session, year: int) -> list[Ruck]:
    return list(session.scalars(select(Ruck).where(in_year(year)).order_by(*NEWEST_FIRST)))


def months_in_year(session: Session, year: int) -> list[Month]:
    """Group the rucks of a year by month. Newest month first."""
    months: list[Month] = []
    for ruck in rucks_in_year(session, year):
        first_day = ruck.local_date.replace(day=1)
        if not months or months[-1].first_day != first_day:
            months.append(Month(first_day=first_day, rucks=[]))
        months[-1].rucks.append(ruck)
    return months


def years_with_rucks(session: Session) -> list[int]:
    """Return each year that has a ruck. Newest first."""
    year = func.strftime("%Y", Ruck.local_date)
    return [int(value) for value in session.scalars(select(year).distinct().order_by(year.desc()))]


def get_ruck(session: Session, ruck_id: int) -> Ruck | None:
    return session.get(Ruck, ruck_id)


def page_number(session: Session, ruck: Ruck) -> int:
    """Count the rucks of the same year up to this one. The first ruck is page 1."""
    position = tuple_(Ruck.local_date, Ruck.started_at, Ruck.id)
    here = (ruck.local_date, ruck.started_at, ruck.id)
    return session.scalar(
        select(func.count()).select_from(Ruck).where(in_year(ruck.local_date.year), position <= here)
    )


def neighbours(session: Session, ruck: Ruck) -> tuple[Ruck | None, Ruck | None]:
    """Return the ruck before this one and the ruck after it."""
    position = tuple_(Ruck.local_date, Ruck.started_at, Ruck.id)
    here = (ruck.local_date, ruck.started_at, ruck.id)
    before = session.scalars(select(Ruck).where(position < here).order_by(*NEWEST_FIRST).limit(1)).first()
    after = session.scalars(select(Ruck).where(position > here).order_by(*OLDEST_FIRST).limit(1)).first()
    return before, after


def last_pack_weight(session: Session) -> float | None:
    """Return the pack weight of the newest ruck that has one."""
    return session.scalar(
        select(Ruck.pack_weight_lb).where(Ruck.pack_weight_lb.is_not(None)).order_by(*NEWEST_FIRST).limit(1)
    )


def recent_health_workouts(session: Session, limit: int = 10) -> list[tuple[HealthWorkout, int | None]]:
    """Return the newest workouts from Apple Health. Each comes with the id of its ruck, or None."""
    rows = session.execute(
        select(HealthWorkout, Ruck.id)
        .outerjoin(Ruck, Ruck.source_id == HealthWorkout.source_id)
        .order_by(HealthWorkout.started_at.desc(), HealthWorkout.id.desc())
        .limit(limit)
    )
    return [(workout, ruck_id) for workout, ruck_id in rows]
