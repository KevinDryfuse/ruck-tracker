"""The map of a route: the line of the ruck over the contour lines of the ground.

The server draws the map as SVG. The page needs no script.
The drawing holds no latitude and no longitude. It has its own numbers, from 0 to WIDTH.

With a tile server in the settings, the line lies on a real map. app.tiles makes that picture.
With no tile server, or when it is out of reach, the line lies on the contour lines alone.

The map shows the whole route, unless the HIDE_ROUTE_ENDS setting is on. Then:
- The map shows no point inside a hidden place. app.places has the circles.
- A route gets no map when no circle hides its start or its end.
- The frame comes from the visible part alone. The hidden part changes nothing on the map.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.health import unpack_route
from app.models import Route, Ruck
from app.places import EARTH_RADIUS_M, Circle, all_places, circles_of, distance_m, is_hidden
from app.terrain import Terrain
from app.tiles import Ground, base_map, want_small
from app.units import meters_to_feet

# The width of the drawing, in its own units.
WIDTH = 1000
# Between two hidden places, a part of the route shorter than this is a speck. Leave it off. Metres.
MIN_PART_M = 150.0
# A whole route shorter than this has nothing to show. Metres.
MIN_ROUTE_M = 20.0
# The map shows ground this wide at the least. Metres.
MIN_SPAN_M = 500.0
# Empty ground around the route, as a share of its size.
MARGIN = 0.12
# The height of the drawing as a share of its width, at the least and at the most.
LEAST_SHAPE = 0.5
MOST_SHAPE = 1.2

# Squares of the terrain grid across the map.
GRID_ACROSS = 96
# A terrain file has one height each 30 metres or so.
TERRAIN_STEP_M = 30.0
# The most squares to each side that the map blends into one height.
MAX_BLEND = 4
# Feet of height between two contour lines. The map uses the first that gives MAX_LINES lines or fewer.
INTERVALS_FT = (10, 20, 40, 100, 200, 400, 1000)
MAX_LINES = 14
# Each fifth contour line is heavier.
MAJOR_EACH = 5

# Drop a point that moves a line less than this, in drawing units.
ROUTE_TOLERANCE = 1.5
CONTOUR_TOLERANCE = 1.0
# Drop a point of the route this close to the point before it, in drawing units.
MIN_STEP = 0.5
# The small map in a list is about one eighth of the size of the map. Its line needs fewer points.
SMALL_TOLERANCE = 8.0
# Forget each small map when the app keeps this many.
MOST_SMALL_MAPS = 2000

# The scale bars: the length in metres, and the label.
SCALE_BARS = (
    (76.2, "250 ft"),
    (152.4, "500 ft"),
    (304.8, "1,000 ft"),
    (402.336, "1/4 mile"),
    (804.672, "1/2 mile"),
    (1609.344, "1 mile"),
    (3218.688, "2 miles"),
    (8046.72, "5 miles"),
)
# The scale bar is this share of the width at the most.
MAX_SCALE_SHARE = 0.3

# A position on the ground: latitude and longitude.
Position = tuple[float, float]
# A position on the drawing, in its own units.
Spot = tuple[float, float]
# One side of a square of the terrain grid: "h" for a top or a bottom, "v" for a left or a right.
# Then the column and the row of its first corner.
Side = tuple[str, int, int]

# For each mix of high and low corners of a square: the sides that a contour line joins.
# The corners count 8 for top left, 4 for top right, 2 for bottom right, 1 for bottom left.
JOINS = {
    1: (("left", "bottom"),),
    2: (("bottom", "right"),),
    3: (("left", "right"),),
    4: (("top", "right"),),
    6: (("top", "bottom"),),
    7: (("top", "left"),),
    8: (("top", "left"),),
    9: (("top", "bottom"),),
    11: (("top", "right"),),
    12: (("left", "right"),),
    13: (("bottom", "right"),),
    14: (("left", "bottom"),),
}
# Two opposite corners are high. The middle of the square says which pair the lines cut off.
AROUND_TOP_LEFT = (("top", "left"), ("bottom", "right"))
AROUND_TOP_RIGHT = (("top", "right"), ("left", "bottom"))


@dataclass(frozen=True)
class Contour:
    # The "d" of an SVG path. It holds each contour line of one weight.
    path: str
    major: bool


@dataclass(frozen=True)
class Sketch:
    """What the page needs to draw the map."""

    width: int
    height: int
    # Each visible part of the route, as the "points" of an SVG polyline.
    lines: tuple[str, ...]
    # True when the map leaves off the ground near the start and the end.
    ends_hidden: bool
    contours: tuple[Contour, ...]
    # Feet of height between two contour lines. None for a map with no contour lines.
    interval_ft: int | None
    # The scale bar: its length as a percent of the width, and its label.
    scale_percent: float
    scale_label: str
    # The ground that the map shows. It is for the real map. No page shows it.
    ground: Ground = field(repr=False)
    # The file name of the picture of the real map. None means the map has contour lines alone.
    base: str | None = None


@dataclass(frozen=True)
class SmallMap:
    """What a list of rucks needs to draw the small map of a route."""

    width: int
    height: int
    # Each visible part of the route, as the "points" of an SVG polyline.
    lines: tuple[str, ...]
    # The ground that the map shows. It is for the real map. No page shows it.
    ground: Ground = field(repr=False)
    # The file name of the small picture of the real map. None when the app has no tile server.
    base: str | None = None


@dataclass(frozen=True)
class Frame:
    """The piece of ground that the map shows."""

    # The middle of the map.
    lat: float
    lon: float
    width_m: float
    height_m: float

    @property
    def per_metre(self) -> float:
        """Drawing units for each metre of ground."""
        return WIDTH / self.width_m

    @property
    def height(self) -> int:
        """The height of the drawing, in its own units."""
        return round(self.height_m * self.per_metre)

    def spot(self, lat: float, lon: float) -> Spot:
        """Where a position on the ground is on the drawing. North is up."""
        east = math.radians(lon - self.lon) * EARTH_RADIUS_M * math.cos(math.radians(self.lat))
        north = math.radians(lat - self.lat) * EARTH_RADIUS_M
        return ((east + self.width_m / 2) * self.per_metre, (self.height_m / 2 - north) * self.per_metre)

    def position(self, x: float, y: float) -> Position:
        """Undo spot."""
        east = x / self.per_metre - self.width_m / 2
        north = self.height_m / 2 - y / self.per_metre
        return (
            self.lat + math.degrees(north / EARTH_RADIUS_M),
            self.lon + math.degrees(east / (EARTH_RADIUS_M * math.cos(math.radians(self.lat)))),
        )


# ---------- The part of the route that the map shows ----------


def length_m(part: Sequence[Position]) -> float:
    return sum(distance_m(*here, *there) for here, there in zip(part, part[1:], strict=False))


def ends_are_hidden(points: Sequence, circles: Sequence[Circle]) -> bool:
    """True when a circle hides the start of the route and a circle hides its end."""
    first, last = points[0], points[-1]
    return is_hidden(circles, first[0], first[1]) and is_hidden(circles, last[0], last[1])


def visible_parts(points: Sequence, circles: Sequence[Circle], least_m: float = MIN_PART_M) -> list[list[Position]]:
    """Cut the route at each hidden place. Return each part that is long enough to draw."""
    parts: list[list[Position]] = []
    part: list[Position] = []
    for point in points:
        if is_hidden(circles, point[0], point[1]):
            if part:
                parts.append(part)
                part = []
        else:
            part.append((point[0], point[1]))
    if part:
        parts.append(part)
    return [part for part in parts if len(part) >= 2 and length_m(part) >= least_m]


def frame_for(parts: Sequence[Sequence[Position]]) -> Frame:
    """Fit the frame around the visible parts. The hidden part has no say in it."""
    lats = [lat for part in parts for lat, _ in part]
    lons = [lon for part in parts for _, lon in part]
    lat = (min(lats) + max(lats)) / 2
    lon = (min(lons) + max(lons)) / 2
    north = math.radians(max(lats) - min(lats)) * EARTH_RADIUS_M
    east = math.radians(max(lons) - min(lons)) * EARTH_RADIUS_M * math.cos(math.radians(lat))

    width_m = max(east * (1 + 2 * MARGIN), MIN_SPAN_M)
    height_m = max(north * (1 + 2 * MARGIN), MIN_SPAN_M * LEAST_SHAPE)
    # Keep the drawing between a wide strip and a tall card.
    width_m = max(width_m, height_m / MOST_SHAPE)
    height_m = max(height_m, width_m * LEAST_SHAPE)
    return Frame(lat, lon, width_m, height_m)


# ---------- Lines ----------


def thin(spots: Sequence[Spot], step: float) -> list[Spot]:
    """Drop each spot that is closer than `step` to the spot kept before it. Keep both ends."""
    kept = [spots[0]]
    for spot in spots[1:-1]:
        if math.dist(spot, kept[-1]) >= step:
            kept.append(spot)
    if len(spots) > 1:
        kept.append(spots[-1])
    return kept


def simplify(spots: Sequence[Spot], tolerance: float) -> list[Spot]:
    """Drop each spot that moves the line less than the tolerance. Keep both ends."""
    if len(spots) < 3:
        return list(spots)

    keep = [False] * len(spots)
    keep[0] = keep[-1] = True
    spans = [(0, len(spots) - 1)]
    while spans:
        first, last = spans.pop()
        ax, ay = spots[first]
        dx, dy = spots[last][0] - ax, spots[last][1] - ay
        length_squared = dx * dx + dy * dy

        worst, worst_index = 0.0, 0
        for index in range(first + 1, last):
            px, py = spots[index]
            # How far the spot is from the straight line between the two ends of the span.
            along = 0.0
            if length_squared:
                along = min(1.0, max(0.0, ((px - ax) * dx + (py - ay) * dy) / length_squared))
            off = math.hypot(px - ax - along * dx, py - ay - along * dy)
            if off > worst:
                worst, worst_index = off, index

        if worst > tolerance:
            keep[worst_index] = True
            spans.append((first, worst_index))
            spans.append((worst_index, last))
    return [spot for spot, kept in zip(spots, keep, strict=True) if kept]


def polyline(spots: Sequence[Spot]) -> str:
    return " ".join(f"{x:.1f},{y:.1f}" for x, y in spots)


def path_of(spots: Sequence[Spot]) -> str:
    head, *rest = (f"{x:.0f} {y:.0f}" for x, y in spots)
    return f"M{head}" + "".join(f"L{spot}" for spot in rest)


# ---------- Contour lines ----------


def blend_line(values: Sequence[float], reach: int) -> list[float]:
    """Give each value the mean of its neighbours, `reach` to each side."""
    sums = [0.0]
    for value in values:
        sums.append(sums[-1] + value)
    blended = []
    for index in range(len(values)):
        first = max(0, index - reach)
        last = min(len(values) - 1, index + reach)
        blended.append((sums[last + 1] - sums[first]) / (last - first + 1))
    return blended


def blend(grid: Sequence[Sequence[float]], reach: int) -> list[list[float]]:
    """Smooth the grid. The terrain files have whole metres, and whole metres make steps."""
    rows = [blend_line(row, reach) for row in grid]
    columns = [blend_line(column, reach) for column in zip(*rows, strict=True)]
    return [list(row) for row in zip(*columns, strict=True)]


def ground_grid(frame: Frame, terrain_dir: str) -> list[list[float]] | None:
    """The height of the ground on a grid over the map, in feet. The north row is first.

    Return None when the terrain files do not cover the map.
    """
    across = GRID_ACROSS
    down = max(2, round(across * frame.height_m / frame.width_m))
    reach = min(MAX_BLEND, max(1, round(TERRAIN_STEP_M * across / frame.width_m)))
    # Read some ground past each edge. The blend then has real neighbours at the edge of the map.
    extra = 2 * reach

    rows = []
    with Terrain(Path(terrain_dir)) as terrain:
        for row in range(-extra, down + extra + 1):
            heights = []
            for column in range(-extra, across + extra + 1):
                lat, lon = frame.position(WIDTH * column / across, frame.height * row / down)
                height = terrain.height(lat, lon)
                if height is None:
                    return None
                heights.append(meters_to_feet(height))
            rows.append(heights)

    for _ in range(2):
        rows = blend(rows, reach)
    return [heights[extra:-extra] for heights in rows[extra:-extra]]


def trace(grid: Sequence[Sequence[float]], interval: float) -> dict[int, list[tuple[Side, Side]]]:
    """Find where each contour line crosses each square of the grid.

    Return the crossings of each line. The key of a line is its height divided by the interval.
    """
    found: dict[int, list[tuple[Side, Side]]] = {}
    for row in range(len(grid) - 1):
        for column in range(len(grid[row]) - 1):
            top_left, top_right = grid[row][column], grid[row][column + 1]
            bottom_left, bottom_right = grid[row + 1][column], grid[row + 1][column + 1]
            low = min(top_left, top_right, bottom_left, bottom_right)
            high = max(top_left, top_right, bottom_left, bottom_right)
            sides = {
                "top": ("h", column, row),
                "bottom": ("h", column, row + 1),
                "left": ("v", column, row),
                "right": ("v", column + 1, row),
            }

            # Each line above the lowest corner and not above the highest corner crosses this square.
            for step in range(math.floor(low / interval) + 1, math.floor(high / interval) + 1):
                level = step * interval
                mix = (
                    8 * (top_left >= level)
                    + 4 * (top_right >= level)
                    + 2 * (bottom_right >= level)
                    + 1 * (bottom_left >= level)
                )
                if mix in (5, 10):
                    middle_is_high = (top_left + top_right + bottom_left + bottom_right) / 4 >= level
                    joins = AROUND_TOP_LEFT if middle_is_high == (mix == 5) else AROUND_TOP_RIGHT
                else:
                    joins = JOINS[mix]
                found.setdefault(step, []).extend((sides[one], sides[other]) for one, other in joins)
    return found


def chains(joins: Sequence[tuple[Side, Side]]) -> list[list[Side]]:
    """Put the crossings of one contour line in order. A line that closes ends on its first side."""
    links: dict[Side, list[Side]] = {}
    for one, other in joins:
        links.setdefault(one, []).append(other)
        links.setdefault(other, []).append(one)

    seen: set[Side] = set()

    def walk(start: Side) -> list[Side]:
        chain = [start]
        seen.add(start)
        while True:
            onward = next((side for side in links[chain[-1]] if side not in seen), None)
            if onward is None:
                return chain
            chain.append(onward)
            seen.add(onward)

    # A line that leaves the map has two loose ends. Start at a loose end.
    found = [walk(side) for side, others in links.items() if len(others) == 1 and side not in seen]
    # Each line left over is a closed ring.
    for side in links:
        if side not in seen:
            ring = walk(side)
            found.append([*ring, ring[0]])
    return found


def crossing(grid: Sequence[Sequence[float]], side: Side, level: float) -> tuple[float, float]:
    """Where a contour line crosses one side, as a column and a row of the grid."""
    kind, column, row = side
    first = grid[row][column]
    second = grid[row][column + 1] if kind == "h" else grid[row + 1][column]
    share = (level - first) / (second - first)
    return (column + share, row) if kind == "h" else (column, row + share)


def draw_contours(frame: Frame, terrain_dir: str) -> tuple[tuple[Contour, ...], int | None]:
    """Draw the contour lines of the ground under the map. Return them with the feet between two lines."""
    grid = ground_grid(frame, terrain_dir)
    if grid is None:
        return (), None

    low = min(min(row) for row in grid)
    high = max(max(row) for row in grid)
    interval = next(
        (feet for feet in INTERVALS_FT if math.floor(high / feet) - math.floor(low / feet) <= MAX_LINES),
        INTERVALS_FT[-1],
    )

    across, down = len(grid[0]) - 1, len(grid) - 1
    paths: dict[bool, list[str]] = {False: [], True: []}
    for step, joins in sorted(trace(grid, interval).items()):
        for chain in chains(joins):
            spots = [
                (WIDTH * column / across, frame.height * row / down)
                for column, row in (crossing(grid, side, step * interval) for side in chain)
            ]
            paths[step % MAJOR_EACH == 0].append(path_of(simplify(spots, CONTOUR_TOLERANCE)))

    contours = tuple(Contour("".join(paths[major]), major) for major in (False, True) if paths[major])
    return contours, interval if contours else None


# ---------- The map ----------


def scale_bar(width_m: float) -> tuple[float, str]:
    """Pick the longest scale bar that fits. Return its length as a percent of the width, and its label."""
    metres, label = max(
        (bar for bar in SCALE_BARS if bar[0] <= width_m * MAX_SCALE_SHARE),
        default=SCALE_BARS[0],
    )
    return 100 * metres / width_m, label


def outline(points: Sequence, circles: Sequence[Circle] | None) -> tuple[Frame, list[list[Spot]]] | None:
    """Fit the frame to the route. Return it with each visible part of the route on the drawing.

    Return None when the map has nothing to show, or must show nothing.
    `circles` are the hidden places. None means the map hides nothing and shows the whole route.
    """
    hide = circles is not None
    if len(points) < 2 or (hide and not ends_are_hidden(points, circles)):
        return None
    parts = visible_parts(points, circles, MIN_PART_M) if hide else visible_parts(points, (), MIN_ROUTE_M)
    if not parts:
        return None
    frame = frame_for(parts)
    return frame, [thin([frame.spot(lat, lon) for lat, lon in part], MIN_STEP) for part in parts]


def ground_of(frame: Frame) -> Ground:
    """The ground at the edges of the drawing."""
    return (*frame.position(0, 0), *frame.position(WIDTH, frame.height))


def build_sketch(points: Sequence, circles: Sequence[Circle] | None, terrain_dir: str) -> Sketch | None:
    """Draw the map of a route. Return None when the map has nothing to show, or must show nothing."""
    drawn = outline(points, circles)
    if drawn is None:
        return None
    frame, parts = drawn
    lines = tuple(polyline(simplify(part, ROUTE_TOLERANCE)) for part in parts)
    contours, interval_ft = draw_contours(frame, terrain_dir)
    scale_percent, scale_label = scale_bar(frame.width_m)
    return Sketch(
        width=WIDTH,
        height=frame.height,
        lines=lines,
        ends_hidden=circles is not None,
        contours=contours,
        interval_ft=interval_ft,
        scale_percent=scale_percent,
        scale_label=scale_label,
        ground=ground_of(frame),
    )


@lru_cache(maxsize=64)
def sketch_of(packed: bytes, circles: tuple[Circle, ...] | None, terrain_dir: str) -> Sketch | None:
    """Draw the map of a packed route. Keep the last maps, because a map takes time to draw."""
    return build_sketch(unpack_route(packed), circles, terrain_dir)


def circles_to_use(session: Session, settings: Settings) -> tuple[Circle, ...] | None:
    """The circles that the maps leave off. None when the maps show the whole route."""
    return circles_of(all_places(session)) if settings.hide_route_ends else None


def on_a_real_map(sketch: Sketch | None, settings: Settings) -> Sketch | None:
    """Put the real map under the route. Keep the contour lines alone when there is no real map."""
    if sketch is None or not settings.map_tile_url:
        return sketch
    name = base_map(sketch.ground, settings.map_tile_url, Path(settings.tile_dir))
    return replace(sketch, base=name) if name else sketch


def shared_sketch(session: Session, ruck_id: int, settings: Settings) -> Sketch | None:
    """The map for the page of a ruck. None unless the desk shared the route."""
    packed = session.scalar(select(Route.points).where(Route.ruck_id == ruck_id, Route.shared.is_(True)))
    if packed is None:
        return None
    return on_a_real_map(sketch_of(packed, circles_to_use(session, settings), settings.terrain_dir), settings)


def preview_sketch(session: Session, ruck: Ruck, settings: Settings) -> Sketch | None:
    """The map for the desk. It is the same map the page shows after the desk shares the route."""
    if ruck.route is None:
        return None
    return on_a_real_map(sketch_of(ruck.route.points, circles_to_use(session, settings), settings.terrain_dir), settings)


# ---------- The small map, for a list of rucks ----------

# The small maps that the app made, by route. A route never changes, so its small map stays right.
SMALL_MAPS: dict[tuple, SmallMap | None] = {}


def build_small_map(points: Sequence, circles: Sequence[Circle] | None) -> SmallMap | None:
    """Draw the small map of a route. It shows the same ground as the map. Its line has fewer points."""
    drawn = outline(points, circles)
    if drawn is None:
        return None
    frame, parts = drawn
    lines = tuple(" ".join(f"{x:.0f},{y:.0f}" for x, y in simplify(part, SMALL_TOLERANCE)) for part in parts)
    return SmallMap(width=WIDTH, height=frame.height, lines=lines, ground=ground_of(frame))


def small_maps(session: Session, ruck_ids: Sequence[int], settings: Settings) -> dict[int, SmallMap]:
    """The small map of each shared route, by the id of its ruck.

    This asks the tile server for nothing. It gives each small map the name of its
    small picture of the real map. The app makes the picture when a browser asks for it.
    """
    if not ruck_ids:
        return {}
    circles = circles_to_use(session, settings)
    shared = session.execute(
        select(Route.ruck_id, Route.point_count, Route.created_at).where(
            Route.ruck_id.in_(ruck_ids), Route.shared.is_(True)
        )
    ).all()

    maps: dict[int, SmallMap] = {}
    for ruck_id, point_count, created_at in shared:
        # The id alone is not enough. The database can give the id of a deleted ruck to a new ruck.
        key = (settings.database_url, ruck_id, point_count, created_at, circles)
        if key not in SMALL_MAPS:
            if len(SMALL_MAPS) >= MOST_SMALL_MAPS:
                SMALL_MAPS.clear()
            # Read the points only for a route with no small map yet. The points are the large part of a route.
            packed = session.scalar(select(Route.points).where(Route.ruck_id == ruck_id))
            SMALL_MAPS[key] = build_small_map(unpack_route(packed), circles)
        small = SMALL_MAPS[key]
        if small is None:
            continue
        if settings.map_tile_url:
            small = replace(small, base=want_small(small.ground, settings.map_tile_url, Path(settings.tile_dir)))
        maps[ruck_id] = small
    return maps


def warm_small_maps(open_session: Callable[[], Session], settings: Settings, batch: int = 200) -> int:
    """Draw the small map of each shared route. Return how many routes are shared.

    The app runs this when it starts. A visitor then does not wait for a list of rucks.
    """
    with open_session() as session:
        # Newest first. The Trailhead and the top of the log are ready first.
        ids = list(session.scalars(select(Route.ruck_id).where(Route.shared.is_(True)).order_by(Route.ruck_id.desc())))
        for start in range(0, len(ids), batch):
            small_maps(session, ids[start : start + batch], settings)
    return len(ids)
