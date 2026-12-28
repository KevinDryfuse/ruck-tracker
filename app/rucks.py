"""Questions the pages ask about rucks."""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Ruck
from app.units import meters_to_miles


def miles_in_year(session: Session, year: int) -> float:
    """Add up the miles of each ruck that started in the given year."""
    total_m = session.scalar(
        select(func.coalesce(func.sum(Ruck.distance_m), 0.0)).where(
            Ruck.local_date >= date(year, 1, 1),
            Ruck.local_date <= date(year, 12, 31),
        )
    )
    return meters_to_miles(total_m or 0.0)
