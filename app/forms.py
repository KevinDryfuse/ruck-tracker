"""Read and check the forms of the desk: a ruck, and an item of gear."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from zoneinfo import ZoneInfo

from app.formatting import duration_for_form, fmt_weight
from app.models import GEAR_KINDS, KIND_SHOES, Gear, Ruck
from app.units import feet_to_meters, miles_to_meters, parse_duration

# A ruck with no start time gets noon. The pages never show the time.
DEFAULT_START = time(12, 0)

MAX_MILES = 100.0
MAX_PACK_LB = 200.0
MAX_CLIMB_FT = 30000.0
MAX_TITLE = 200
MAX_LOG_ENTRY = 20000

FIELDS = ("date", "time", "miles", "duration", "climb_ft", "pack_lb", "shoes", "title", "log_entry")

MAX_GEAR_NAME = 120
MAX_GEAR_NOTE = 500
MAX_GEAR_MILES = 20000.0
MAX_GEAR_LB = 500.0

GEAR_FIELDS = (
    "kind",
    "name",
    "note",
    "started_on",
    "retired_on",
    "weight_lb",
    "start_miles",
    "life_miles",
    "worn_now",
    "mark_rucks",
)


@dataclass(frozen=True)
class RuckData:
    """The checked values, in the units the database uses."""

    started_at: datetime
    local_date: date
    distance_m: float
    duration_s: int | None
    elevation_gain_m: float | None
    pack_weight_lb: float | None
    shoes_id: int | None
    title: str | None
    log_entry: str | None

    def apply_to(self, ruck: Ruck) -> None:
        ruck.started_at = self.started_at
        ruck.local_date = self.local_date
        ruck.distance_m = self.distance_m
        ruck.duration_s = self.duration_s
        ruck.elevation_gain_m = self.elevation_gain_m
        ruck.pack_weight_lb = self.pack_weight_lb
        ruck.shoes_id = self.shoes_id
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


def parse_ruck_form(raw: dict[str, str], tz: ZoneInfo, pairs: Collection[int] = ()) -> RuckForm:
    """Check the form text. Fill `data` when each value is good.

    `pairs` holds the id of each pair of shoes the ruck can have.
    """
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

    shoes_id = None
    if values["shoes"]:
        if values["shoes"].isdigit() and int(values["shoes"]) in pairs:
            shoes_id = int(values["shoes"])
        else:
            errors["shoes"] = "Pick a pair from the list."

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
        shoes_id=shoes_id,
        title=values["title"] or None,
        log_entry=values["log_entry"] or None,
    )
    return form


def blank_form(today: date, pack_lb: float | None, shoes_id: int | None = None) -> RuckForm:
    """Start a new ruck on today's date, with the pack weight of the last ruck and the pair worn now."""
    values = dict.fromkeys(FIELDS, "")
    values["date"] = today.isoformat()
    if pack_lb is not None:
        values["pack_lb"] = fmt_weight(pack_lb)
    if shoes_id is not None:
        values["shoes"] = str(shoes_id)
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
            "shoes": "" if ruck.shoes_id is None else str(ruck.shoes_id),
            "title": ruck.title or "",
            "log_entry": ruck.log_entry or "",
        }
    )


@dataclass(frozen=True)
class GearData:
    """The checked values of one item of gear."""

    kind: str
    name: str
    note: str | None
    started_on: date | None
    retired_on: date | None
    weight_lb: float | None
    start_miles: float
    life_miles: float | None
    worn_now: bool
    # Give the pair to each ruck that has none, from the first day on.
    mark_rucks: bool

    def apply_to(self, gear: Gear) -> None:
        gear.kind = self.kind
        gear.name = self.name
        gear.note = self.note
        gear.started_on = self.started_on
        gear.retired_on = self.retired_on
        gear.weight_lb = self.weight_lb
        gear.start_miles = self.start_miles
        gear.life_miles = self.life_miles
        gear.worn_now = self.worn_now


@dataclass
class GearForm:
    # The text as typed. The form shows it again when a value is wrong.
    values: dict[str, str]
    errors: dict[str, str] = field(default_factory=dict)
    data: GearData | None = None

    @property
    def ok(self) -> bool:
        return self.data is not None


def _day(text: str, name: str, errors: dict[str, str]) -> date | None:
    """Read an optional date. Record an error when it is wrong."""
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        errors[name] = "Give the date as year-month-day."
        return None


def parse_gear_form(raw: dict[str, str]) -> GearForm:
    """Check the form text. Fill `data` when each value is good."""
    values = {name: (raw.get(name) or "").strip() for name in GEAR_FIELDS}
    errors: dict[str, str] = {}

    if values["kind"] not in GEAR_KINDS:
        errors["kind"] = "Pick a kind from the list."
    shoes = values["kind"] == KIND_SHOES

    if not values["name"]:
        errors["name"] = "Give the item a name."
    elif len(values["name"]) > MAX_GEAR_NAME:
        errors["name"] = f"Keep the name under {MAX_GEAR_NAME} characters."
    if len(values["note"]) > MAX_GEAR_NOTE:
        errors["note"] = f"Keep the note under {MAX_GEAR_NOTE} characters."

    started_on = _day(values["started_on"], "started_on", errors)
    retired_on = _day(values["retired_on"], "retired_on", errors)
    if started_on and retired_on and retired_on < started_on:
        errors["retired_on"] = "Give a last day on or after the first day."

    weight_lb = _number(values["weight_lb"], "weight_lb", errors, least=0, most=MAX_GEAR_LB, what="the weight")
    start_miles = _number(
        values["start_miles"], "start_miles", errors, least=0, most=MAX_GEAR_MILES, what="the miles"
    )
    life_miles = _number(values["life_miles"], "life_miles", errors, least=1, most=MAX_GEAR_MILES, what="the miles")

    mark_rucks = shoes and bool(values["mark_rucks"])
    if mark_rucks and started_on is None and "started_on" not in errors:
        errors["started_on"] = "Give the first day. The app marks the rucks from that day on."

    form = GearForm(values=values, errors=errors)
    if errors:
        return form

    # Only a pair of shoes has miles. A retired pair is not the pair worn now.
    form.data = GearData(
        kind=values["kind"],
        name=values["name"],
        note=values["note"] or None,
        started_on=started_on,
        retired_on=retired_on,
        weight_lb=weight_lb,
        start_miles=(start_miles or 0.0) if shoes else 0.0,
        life_miles=life_miles if shoes else None,
        worn_now=shoes and bool(values["worn_now"]) and retired_on is None,
        mark_rucks=mark_rucks,
    )
    return form


def blank_gear_form(today: date) -> GearForm:
    """Start a new pair of shoes that is in use from today."""
    values = dict.fromkeys(GEAR_FIELDS, "")
    values["kind"] = KIND_SHOES
    values["started_on"] = today.isoformat()
    return GearForm(values=values)


def gear_form_for(gear: Gear) -> GearForm:
    """Fill the form with a saved item."""
    return GearForm(
        values={
            "kind": gear.kind,
            "name": gear.name,
            "note": gear.note or "",
            "started_on": "" if gear.started_on is None else gear.started_on.isoformat(),
            "retired_on": "" if gear.retired_on is None else gear.retired_on.isoformat(),
            "weight_lb": "" if gear.weight_lb is None else fmt_weight(gear.weight_lb),
            "start_miles": "" if not gear.start_miles else f"{gear.start_miles:g}",
            "life_miles": "" if gear.life_miles is None else f"{gear.life_miles:g}",
            "worn_now": "1" if gear.worn_now else "",
            "mark_rucks": "",
        }
    )
