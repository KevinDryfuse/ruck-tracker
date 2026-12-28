"""Unit conversions. The database stores metres and seconds. The pages show miles and feet."""

from __future__ import annotations

METERS_PER_MILE = 1609.344
METERS_PER_FOOT = 0.3048


def meters_to_miles(meters: float) -> float:
    return meters / METERS_PER_MILE


def miles_to_meters(miles: float) -> float:
    return miles * METERS_PER_MILE


def meters_to_feet(meters: float) -> float:
    return meters / METERS_PER_FOOT


def feet_to_meters(feet: float) -> float:
    return feet * METERS_PER_FOOT


def parse_duration(text: str) -> int | None:
    """Read a duration and return seconds. Return None for empty text.

    "1:23" is 1 hour 23 minutes. "1:23:45" adds seconds. A plain number is minutes.
    """
    text = text.strip()
    if not text:
        return None

    if ":" not in text:
        minutes = float(text)
        if minutes < 0:
            raise ValueError("a duration cannot be negative")
        return round(minutes * 60)

    parts = text.split(":")
    if len(parts) not in (2, 3) or not all(part.isdigit() for part in parts):
        raise ValueError("use h:mm or h:mm:ss")

    hours, minutes = int(parts[0]), int(parts[1])
    seconds = int(parts[2]) if len(parts) == 3 else 0
    if minutes > 59 or seconds > 59:
        raise ValueError("minutes and seconds stop at 59")
    return hours * 3600 + minutes * 60 + seconds
