"""Unit conversions. The database stores metres. The pages show miles."""

METERS_PER_MILE = 1609.344


def meters_to_miles(meters: float) -> float:
    return meters / METERS_PER_MILE


def miles_to_meters(miles: float) -> float:
    return miles * METERS_PER_MILE
