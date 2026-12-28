"""Read and check the add-a-ruck form."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from app.formatting import duration_for_form, fmt_weight
from app.models import Ruck
from app.units import feet_to_meters, miles_to_meters, parse_duration

# A ruck with no start time gets noon. The pages never show the time.
DEFAULT_START = time(12, 0)

MAX_MILES = 100.0
MAX_PACK_LB = 200.0
MAX_CLIMB_FT = 30000.0
MAX_TITLE = 200
MAX_LOG_ENTRY = 20000

FIELDS = ("date", "time", "miles", "duration", "climb_ft", "pack_lb", "title", "log_entry")


@dataclass(frozen=True)
class RuckData:
    """The checked values, in the units the database uses."""

    started_at: datetime
    local_date: date
    distance_m: float
    duration_s: int | None
    elevation_gain_m: float | None
    pack_weight_lb: float | None
    title: str | None
    log_entry: str | None

    def apply_to(self, ruck: Ruck) -> None:
        ruck.started_at = self.started_at
        ruck.local_date = self.local_date
        ruck.distance_m = self.distance_m
        ruck.duration_s = self.duration_s
        ruck.elevation_gain_m = self.elevation_gain_m
        ruck.pack_weight_lb = self.pack_weight_lb
        ruck.title = self.title
        ruck.log_entry = self.log_entry


@dataclass
class RuckForm:
    # The text as typed. The form shows it again when a value is wrong.
    values: dict[str, str]
    errors: dict[str, str] = field(default_factory=dict)
    data: RuckData | None = None

    @property
    def ok(self) -> bool:
        return self.data is not None


def _number(text: str, name: str, errors: dict[str, str], *, least: float, most: float, what: str) -> float | None:
    """Read an optional number. Record an error when it is wrong."""
    if not text:
        return None
    try:
        value = float(text.replace(",", ""))
    except ValueError:
        errors[name] = f"Give {what} as a number."
        return None
    if value < least or value > most:
        errors[name] = f"Give {what} between {least:g} and {most:g}."
        return None
    return value


def parse_ruck_form(raw: dict[str, str], tz: ZoneInfo) -> RuckForm:
    """Check the form text. Fill `data` when each value is good."""
    values = {name: (raw.get(name) or "").strip() for name in FIELDS}
    errors: dict[str, str] = {}

    local_date = None
    if not values["date"]:
        errors["date"] = "Give the date of the ruck."
    else:
        try:
            local_date = date.fromisoformat(values["date"])
        except ValueError:
            errors["date"] = "Give the date as year-month-day."

    start = DEFAULT_START
    if values["time"]:
        try:
            start = time.fromisoformat(values["time"])
        except ValueError:
            errors["time"] = "Give the time as hours:minutes, on a 24-hour clock."

    if not values["miles"]:
        errors["miles"] = "Give the miles."
    miles = _number(values["miles"], "miles", errors, least=0.01, most=MAX_MILES, what="the miles")

    duration_s = None
    try:
        duration_s = parse_duration(values["duration"])
    except ValueError:
        errors["duration"] = "Give the time as h:mm, h:mm:ss, or minutes."

    climb_ft = _number(values["climb_ft"], "climb_ft", errors, least=0, most=MAX_CLIMB_FT, what="the climb")
    pack_lb = _number(values["pack_lb"], "pack_lb", errors, least=0, most=MAX_PACK_LB, what="the pack weight")

    if len(values["title"]) > MAX_TITLE:
        errors["title"] = f"Keep the title under {MAX_TITLE} characters."
    if len(values["log_entry"]) > MAX_LOG_ENTRY:
        errors["log_entry"] = f"Keep the log entry under {MAX_LOG_ENTRY:,} characters."

    form = RuckForm(values=values, errors=errors)
    if errors:
        return form

    local_start = datetime.combine(local_date, start, tzinfo=tz)
    form.data = RuckData(
        started_at=local_start.astimezone(UTC).replace(tzinfo=None),
        local_date=local_date,
        distance_m=miles_to_meters(miles),
        duration_s=duration_s,
        elevation_gain_m=None if climb_ft is None else feet_to_meters(climb_ft),
        pack_weight_lb=pack_lb,
        title=values["title"] or None,
        log_entry=values["log_entry"] or None,
    )
    return form


def blank_form(today: date, pack_lb: float | None) -> RuckForm:
    """Start a new ruck on today's date with the pack weight of the last ruck."""
    values = dict.fromkeys(FIELDS, "")
    values["date"] = today.isoformat()
    if pack_lb is not None:
        values["pack_lb"] = fmt_weight(pack_lb)
    return RuckForm(values=values)


def form_for(ruck: Ruck, tz: ZoneInfo) -> RuckForm:
    """Fill the form with a saved ruck."""
    local_start = ruck.started_at.replace(tzinfo=UTC).astimezone(tz)
    return RuckForm(
        values={
            "date": ruck.local_date.isoformat(),
            "time": f"{local_start:%H:%M}",
            "miles": f"{ruck.miles:.2f}",
            "duration": "" if ruck.duration_s is None else duration_for_form(ruck.duration_s),
            "climb_ft": "" if ruck.climb_ft is None else f"{ruck.climb_ft:.0f}",
            "pack_lb": "" if ruck.pack_weight_lb is None else fmt_weight(ruck.pack_weight_lb),
            "title": ruck.title or "",
            "log_entry": ruck.log_entry or "",
        }
    )
