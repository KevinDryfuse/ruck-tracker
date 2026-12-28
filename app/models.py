"""Database tables."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base
from app.formatting import fmt_duration, fmt_pace, fmt_weight
from app.units import meters_to_feet, meters_to_miles

SOURCE_MANUAL = "manual"
SOURCE_APPLE_HEALTH = "apple-health"


class Ruck(Base):
    __tablename__ = "rucks"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)

    # The start time in UTC, with no timezone attached. SQLite does not keep timezones.
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    # The start date on the local calendar. Yearly totals use this column.
    local_date: Mapped[date] = mapped_column(Date, nullable=False, index=True)

    distance_m: Mapped[float] = mapped_column(Float, nullable=False)
    duration_s: Mapped[int | None] = mapped_column(Integer)
    elevation_gain_m: Mapped[float | None] = mapped_column(Float)
    pack_weight_lb: Mapped[float | None] = mapped_column(Float)

    title: Mapped[str | None] = mapped_column(String(200))
    log_entry: Mapped[str | None] = mapped_column(Text)

    # Where the ruck came from: "manual" or "apple-health".
    source: Mapped[str] = mapped_column(String(32), nullable=False, default=SOURCE_MANUAL)
    # The id from the source. It stops the same workout from loading twice.
    source_id: Mapped[str | None] = mapped_column(String(128), unique=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, server_default=func.now(), onupdate=func.now()
    )

    # The pages use these. They are not columns.

    @property
    def miles(self) -> float:
        return meters_to_miles(self.distance_m)

    @property
    def climb_ft(self) -> float | None:
        if self.elevation_gain_m is None:
            return None
        return meters_to_feet(self.elevation_gain_m)

    @property
    def pace(self) -> str | None:
        if self.duration_s is None:
            return None
        return fmt_pace(self.duration_s, self.distance_m)

    @property
    def heading(self) -> str:
        return self.title or "Ruck"

    @property
    def summary(self) -> str:
        """The short line under the title in a list: pack weight and time."""
        bits = []
        if self.pack_weight_lb is not None:
            bits.append(f"{fmt_weight(self.pack_weight_lb)} lb pack")
        if self.duration_s is not None:
            bits.append(fmt_duration(self.duration_s))
        return " · ".join(bits)
