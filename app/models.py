"""Database tables."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import Boolean, Date, DateTime, Float, ForeignKey, Integer, LargeBinary, String, Text, false, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base
from app.formatting import fmt_duration, fmt_pace, fmt_weight
from app.photos import SMALL_EDGE, large_file, small_file
from app.units import meters_to_feet, meters_to_miles

SOURCE_MANUAL = "manual"
SOURCE_APPLE_HEALTH = "apple-health"
# A ruck of a past year, pulled from Strava.
SOURCE_STRAVA = "strava"

KIND_SHOES = "shoes"
KIND_PACK = "pack"
KIND_OTHER = "other"
GEAR_KINDS = (KIND_SHOES, KIND_PACK, KIND_OTHER)

# What the import did with a workout.
OUTCOME_RUCK = "ruck"
OUTCOME_SKIPPED = "skipped"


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

    # The pair of shoes: the id of a row in the gear table. None when no pair is set.
    # The database has no foreign key here. SQLite cannot drop a column that has one.
    # It must rebuild the rucks table, and that rebuild deletes the photos and the route of each ruck.
    # The desk clears this column when it deletes a pair.
    shoes_id: Mapped[int | None] = mapped_column(Integer, index=True)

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

    # The GPS track. A page that does not ask for it does not load it.
    route: Mapped[Route | None] = relationship(
        back_populates="ruck", uselist=False, cascade="all, delete-orphan", passive_deletes=True
    )
    # The photos, in the order the page shows them.
    photos: Mapped[list[Photo]] = relationship(
        back_populates="ruck",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Photo.position, Photo.id",
    )

    # The pages use these. They are not columns.

    @property
    def miles(self) -> float:
        return meters_to_miles(self.distance_m)

    @property
    def needs_notes(self) -> bool:
        """True for a ruck from Apple Health with no log entry."""
        return self.source == SOURCE_APPLE_HEALTH and not self.log_entry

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


class Gear(Base):
    """A pair of shoes, a pack, or another item."""

    __tablename__ = "gear"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # "shoes", "pack" or "other".
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    note: Mapped[str | None] = mapped_column(String(500))

    # The first day of use. None counts from the first ruck in the log.
    started_on: Mapped[date | None] = mapped_column(Date)
    # The last day of use. None while the item is in use.
    retired_on: Mapped[date | None] = mapped_column(Date)
    # What the item weighs. None shows no weight.
    weight_lb: Mapped[float | None] = mapped_column(Float)
    # The miles on the item before its first ruck in the log.
    start_miles: Mapped[float] = mapped_column(Float, nullable=False, default=0.0, server_default="0")
    # Shoes only: the miles a pair is good for. None shows no meter.
    life_miles: Mapped[float | None] = mapped_column(Float)
    # Shoes only: a new ruck gets this pair. One pair at most.
    worn_now: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())

    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    @property
    def retired(self) -> bool:
        return self.retired_on is not None


class Route(Base):
    """The GPS track of one ruck. It is private until the desk shares its map."""

    __tablename__ = "routes"

    ruck_id: Mapped[int] = mapped_column(ForeignKey("rucks.id", ondelete="CASCADE"), primary_key=True)
    # The points, packed by app.health.pack_route.
    points: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    point_count: Mapped[int] = mapped_column(Integer, nullable=False)
    # The page of the ruck shows the map of the route. The desk sets it.
    shared: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=false())
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    ruck: Mapped[Ruck] = relationship(back_populates="route")


class HiddenPlace(Base):
    """A circle that no map draws inside. app.places says why. It is private. No page shows it."""

    __tablename__ = "hidden_places"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The centre of the circle. It is a random distance from the place that the circle hides.
    center_lat: Mapped[float] = mapped_column(Float, nullable=False)
    center_lon: Mapped[float] = mapped_column(Float, nullable=False)
    radius_m: Mapped[float] = mapped_column(Float, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())


class Photo(Base):
    """One photo of a ruck. Its two files are in the photo folder."""

    __tablename__ = "photos"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    ruck_id: Mapped[int] = mapped_column(ForeignKey("rucks.id", ondelete="CASCADE"), nullable=False, index=True)
    # The random name of the two files, with no extension.
    name: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    # The size of the large file, in pixels.
    width: Mapped[int] = mapped_column(Integer, nullable=False)
    height: Mapped[int] = mapped_column(Integer, nullable=False)
    caption: Mapped[str | None] = mapped_column(String(200))
    # The place of the photo on the page. The lowest number comes first.
    position: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    ruck: Mapped[Ruck] = relationship(back_populates="photos")

    @property
    def large_url(self) -> str:
        return f"/photos/{large_file(self.name)}"

    @property
    def small_url(self) -> str:
        return f"/photos/{small_file(self.name)}"

    @property
    def small_width(self) -> int:
        """The width of the small file, in pixels."""
        longest = max(self.width, self.height)
        if longest <= SMALL_EDGE:
            return self.width
        return max(1, round(self.width * SMALL_EDGE / longest))

    @property
    def alt(self) -> str:
        """The words for a visitor who cannot see the photo."""
        return self.caption or "A photo from this ruck"


class HealthWorkout(Base):
    """One workout that Apple Health sent. The row stays when its ruck is deleted.

    The import reads this table first. A deleted ruck then does not come back
    when the phone sends the same workout again.
    """

    __tablename__ = "health_workouts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # The id that Apple Health gives the workout.
    source_id: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    # The workout type as sent, like "Hiking".
    name: Mapped[str | None] = mapped_column(String(100))
    # The start time in UTC, with no timezone attached.
    started_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    local_date: Mapped[date] = mapped_column(Date, nullable=False)
    distance_m: Mapped[float | None] = mapped_column(Float)
    # OUTCOME_RUCK or OUTCOME_SKIPPED.
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    # Why the import skipped the workout.
    note: Mapped[str | None] = mapped_column(String(200))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, server_default=func.now())

    @property
    def miles(self) -> float | None:
        if self.distance_m is None:
            return None
        return meters_to_miles(self.distance_m)
