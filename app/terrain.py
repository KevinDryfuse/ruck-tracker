"""The height of the ground, and the climb of a route over it.

Strava sends no climb and no altitude to Apple Health. The import then works out
the climb from terrain files. A terrain file holds the height of the ground on a
grid. It covers one degree of latitude by one degree of longitude.

The name of a file is the south-west corner of its square, like N39W085.hgt.
tools/get_terrain.py downloads a file. The app itself never uses the network for this.
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from pathlib import Path

# A rise or a dip smaller than this is noise, not climb. Metres.
CLIMB_STEP_M = 3.0
# The value in a terrain file for a point with no height.
VOID = -32768


def tile_name(lat: float, lon: float) -> str:
    """Name the terrain file that holds this position."""
    south, west = math.floor(lat), math.floor(lon)
    return f"{'S' if south < 0 else 'N'}{abs(south):02d}{'W' if west < 0 else 'E'}{abs(west):03d}"


class Tile:
    """One open terrain file.

    The file is rows of heights, the north row first. Each height is a 16-bit
    integer in metres, big-endian. The file has no header.
    """

    def __init__(self, path: Path, south: int, west: int) -> None:
        size = path.stat().st_size
        self.side = math.isqrt(size // 2)
        if self.side < 2 or self.side * self.side * 2 != size:
            raise ValueError(f"{path.name} is not a terrain file.")
        self.south = south
        self.west = west
        self._file = path.open("rb")
        self._rows: dict[int, tuple[int, ...]] = {}

    def close(self) -> None:
        self._file.close()

    def _row(self, index: int) -> tuple[int, ...]:
        """Read one row of heights. Keep it, because a route stays near its last point."""
        row = self._rows.get(index)
        if row is None:
            self._file.seek(index * self.side * 2)
            row = struct.unpack(f">{self.side}h", self._file.read(self.side * 2))
            self._rows[index] = row
        return row

    def height(self, lat: float, lon: float) -> float | None:
        """The height of the ground at a position, in metres. None where the file has no height."""
        last = self.side - 1
        x = (lon - self.west) * last
        y = (self.south + 1 - lat) * last
        col = min(max(int(x), 0), last - 1)
        row = min(max(int(y), 0), last - 1)
        right = x - col
        down = y - row

        top, bottom = self._row(row), self._row(row + 1)
        corners = (top[col], top[col + 1], bottom[col], bottom[col + 1])
        if VOID in corners:
            return None

        # Blend the four heights around the position.
        north = corners[0] * (1 - right) + corners[1] * right
        south = corners[2] * (1 - right) + corners[3] * right
        return north * (1 - down) + south * down


class Terrain:
    """The terrain files in one folder. Use it in a "with" block. It closes the files at the end."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._tiles: dict[str, Tile | None] = {}
        # The names of the files that a lookup needed and did not find.
        self.missing: set[str] = set()

    def __enter__(self) -> Terrain:
        return self

    def __exit__(self, *_: object) -> None:
        for tile in self._tiles.values():
            if tile is not None:
                tile.close()
        self._tiles.clear()

    def _tile(self, lat: float, lon: float) -> Tile | None:
        name = tile_name(lat, lon)
        if name not in self._tiles:
            try:
                self._tiles[name] = Tile(self.folder / f"{name}.hgt", math.floor(lat), math.floor(lon))
            except (OSError, ValueError):
                self._tiles[name] = None
                self.missing.add(name)
        return self._tiles[name]

    def height(self, lat: float, lon: float) -> float | None:
        tile = self._tile(lat, lon)
        return None if tile is None else tile.height(lat, lon)


def climb_of(heights: list[float]) -> float | None:
    """Add up the rises in a list of heights, in metres. Return None for fewer than two heights.

    - A rise counts when it is CLIMB_STEP_M or more.
    - A dip smaller than CLIMB_STEP_M does not end a rise.
    """
    if len(heights) < 2:
        return None

    climb = 0.0
    low = high = heights[0]
    rising = True
    for height in heights[1:]:
        if rising:
            if height > high:
                high = height
            elif high == low and height < low:
                # No rise yet. Follow the route down to its low point.
                low = high = height
            elif height <= high - CLIMB_STEP_M:
                # The rise is over.
                if high - low >= CLIMB_STEP_M:
                    climb += high - low
                low = height
                rising = False
        elif height < low:
            low = height
        elif height >= low + CLIMB_STEP_M:
            high = height
            rising = True

    if rising and high - low >= CLIMB_STEP_M:
        climb += high - low
    return round(climb, 1)


@dataclass(frozen=True)
class RouteClimb:
    """The climb of one route. climb_m is None when the terrain files do not cover the route."""

    climb_m: float | None
    # The names of the terrain files the route needs and the folder does not have.
    missing: tuple[str, ...] = ()


def climb_over_terrain(folder: Path, route: tuple) -> RouteClimb:
    """Work out the climb of a route from the height of the ground under each point."""
    with Terrain(folder) as terrain:
        heights = [terrain.height(point[0], point[1]) for point in route]
        missing = tuple(sorted(terrain.missing))

    if missing:
        # A climb from part of the route is a wrong number. Give none.
        return RouteClimb(None, missing)
    return RouteClimb(climb_of([height for height in heights if height is not None]))
