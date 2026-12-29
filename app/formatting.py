"""How numbers, dates and text look on the pages."""

from __future__ import annotations

from datetime import date

from app.units import meters_to_miles


def fmt_miles(value: float, places: int = 1) -> str:
    return f"{value:,.{places}f}"


def fmt_whole(value: float) -> str:
    return f"{value:,.0f}"


def fmt_percent(value: float) -> str:
    return f"{value:.2f}%"


def fmt_signed_miles(value: float) -> str:
    """Show 12.34 as "+12.3" and -4 as "−4.0". Zero has no sign."""
    text = fmt_miles(abs(value))
    if float(text.replace(",", "")) == 0:
        return text
    return f"+{text}" if value > 0 else f"−{text}"


def fmt_weight(pounds: float) -> str:
    """Show 35.0 as "35" and 37.5 as "37.5"."""
    return f"{pounds:.1f}".removesuffix(".0")


def long_date(value: date) -> str:
    return f"{value:%A}, {value:%B} {value.day}, {value.year}"


def short_date(value: date) -> str:
    return f"{value:%a}, {value:%b} {value.day}"


def month_year(value: date) -> str:
    return f"{value:%B} {value.year}"


def month_name(value: date) -> str:
    return f"{value:%B}"


def month_short(value: date) -> str:
    return f"{value:%b}"


def day_month(value: date) -> str:
    """Show a date as "Jun 12"."""
    return f"{value:%b} {value.day}"


def day_month_year(value: date) -> str:
    """Show a date as "Jun 12, 2027"."""
    return f"{value:%b} {value.day}, {value.year}"


def fmt_duration(seconds: int) -> str:
    """Show 4980 seconds as "1 h 23 min"."""
    minutes = round(seconds / 60)
    hours, minutes = divmod(minutes, 60)
    if hours == 0:
        return f"{minutes} min"
    return f"{hours} h {minutes:02d} min"


def fmt_clock(seconds: int) -> str:
    """Show 4980 seconds as "1:23", hours and minutes."""
    minutes = round(seconds / 60)
    return f"{minutes // 60}:{minutes % 60:02d}"


def duration_for_form(seconds: int) -> str:
    """Show 4980 seconds as "1:23", the form's own format."""
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if secs:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{hours}:{minutes:02d}"


def fmt_pace(seconds: int, meters: float) -> str | None:
    """Show the minutes for each mile, as "17:42". Return None when there is no distance."""
    miles = meters_to_miles(meters)
    if miles <= 0:
        return None
    pace = round(seconds / miles)
    return f"{pace // 60}:{pace % 60:02d}"


def paragraphs(text: str | None) -> list[str]:
    """Split a log entry at its empty lines."""
    if not text:
        return []
    normal = text.replace("\r\n", "\n")
    return [block.strip() for block in normal.split("\n\n") if block.strip()]


def excerpt(text: str | None, limit: int = 110) -> str:
    """Return the start of a log entry, cut at a word."""
    if not text:
        return ""
    flat = " ".join(text.split())
    if len(flat) <= limit:
        return flat
    return flat[:limit].rsplit(" ", 1)[0] + "…"


FILTERS = {
    "miles": fmt_miles,
    "whole": fmt_whole,
    "percent": fmt_percent,
    "weight": fmt_weight,
    "long_date": long_date,
    "short_date": short_date,
    "month_year": month_year,
    "month_name": month_name,
    "month_short": month_short,
    "day_month": day_month,
    "day_month_year": day_month_year,
    "signed_miles": fmt_signed_miles,
    "duration": fmt_duration,
    "clock": fmt_clock,
    "paragraphs": paragraphs,
    "excerpt": excerpt,
}
