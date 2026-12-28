"""Database tables."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Date, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base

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
