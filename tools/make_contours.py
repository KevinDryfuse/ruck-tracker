"""Draw the contour-line background for the pages.

The lines are the level curves of one made-up height map. Lines from one height
map never cross, the same as the lines on a real topographic map.

Run it from the project folder:

    python tools/make_contours.py

It writes app/static/img/contours.svg. The same input gives the same drawing.
"""

from __future__ import annotations

import math
from pathlib import Path

WIDTH, HEIGHT = 1600, 1200
# The distance between the points where the height is measured.
CELL = 20
# How many lines to draw between the lowest and the highest ground.
LEVELS = 14
# Each fifth line is heavier, like the index lines on a real map.
INDEX_EVERY = 5
STROKE = "#5a3d2b"

OUT = Path(__file__).parent.parent / "app" / "static" / "img" / "contours.svg"

# Each hill: centre x, centre y, height, spread along x, spread along y.
HILLS = [
    (380, 340, 1.00, 230, 170),
    (1190, 800, 0.90, 280, 210),
    (1320, 230, 0.55, 150, 130),
    (260, 1000, 0.60, 190, 150),
    # A low rise between the two big hills. It makes a saddle.
    (800, 560, 0.35, 260, 120),
]


def height(x: float, y: float) -> float:
    """Return the height of the ground at a point."""
    # Bend the map a little, so the hills are not plain ovals.
    bent_x = x + 38 * math.sin(y / 170) + 22 * math.sin(y / 61 + 1.3)
    bent_y = y + 34 * math.sin(x / 190 + 0.7) + 18 * math.sin(x / 73)

    total = 0.0
    for centre_x, centre_y, tall, spread_x, spread_y in HILLS:
        dx = (bent_x - centre_x) / spread_x
        dy = (bent_y - centre_y) / spread_y
        total += tall * math.exp(-(dx * dx + dy * dy) / 2)

    # Tilt the whole map a little, like ground that falls to a river.
    return total + 0.00012 * bent_x - 0.00008 * bent_y


def measure() -> list[list[float]]:
    """Measure the height on a grid of points."""
    columns = WIDTH // CELL + 1
    rows = HEIGHT // CELL + 1
    return [[height(i * CELL, j * CELL) for i in range(columns)] for j in range(rows)]


def crossing(edge: tuple[str, int, int], grid: list[list[float]], level: float) -> tuple[float, float]:
    """Find where a line at this level crosses one edge of the grid."""
    kind, i, j = edge
    if kind == "h":
        # A horizontal edge, from point (i, j) to point (i + 1, j).
        a, b = grid[j][i], grid[j][i + 1]
        return ((i + (level - a) / (b - a)) * CELL, j * CELL)
    # A vertical edge, from point (i, j) to point (i, j + 1).
    a, b = grid[j][i], grid[j + 1][i]
    return (i * CELL, (j + (level - a) / (b - a)) * CELL)


def segments_at(grid: list[list[float]], level: float) -> list[tuple]:
    """Walk each square of the grid and return the short pieces of the line.

    This is "marching squares". Each square has four corners. The corners above
    the level decide which edges the line crosses.
    """
    pieces = []
    for j in range(len(grid) - 1):
        for i in range(len(grid[0]) - 1):
            top_left = grid[j][i] > level
            top_right = grid[j][i + 1] > level
            bottom_right = grid[j + 1][i + 1] > level
            bottom_left = grid[j + 1][i] > level

            top, bottom = ("h", i, j), ("h", i, j + 1)
            left, right = ("v", i, j), ("v", i + 1, j)

            case = 8 * top_left + 4 * top_right + 2 * bottom_right + bottom_left
            if case in (5, 10):
                # Two opposite corners are high. The middle of the square says how they join.
                middle = (grid[j][i] + grid[j][i + 1] + grid[j + 1][i + 1] + grid[j + 1][i]) / 4
                joined = middle > level
                if (case == 5) == joined:
                    pieces += [(top, left), (bottom, right)]
                else:
                    pieces += [(top, right), (bottom, left)]
            elif case in (1, 14):
                pieces.append((left, bottom))
            elif case in (2, 13):
                pieces.append((bottom, right))
            elif case in (3, 12):
                pieces.append((left, right))
            elif case in (4, 11):
                pieces.append((top, right))
            elif case in (6, 9):
                pieces.append((top, bottom))
            elif case in (7, 8):
                pieces.append((top, left))
    return pieces


def join(pieces: list[tuple]) -> list[tuple[list, bool]]:
    """Join the short pieces end to end. Return each line and whether it is a closed ring."""
    at_edge: dict[tuple, list[int]] = {}
    for index, (start, end) in enumerate(pieces):
        at_edge.setdefault(start, []).append(index)
        at_edge.setdefault(end, []).append(index)

    used = [False] * len(pieces)

    def walk(first_piece: int, from_edge: tuple) -> list[tuple]:
        line = [from_edge]
        piece, edge = first_piece, from_edge
        while True:
            used[piece] = True
            start, end = pieces[piece]
            edge = end if start == edge else start
            line.append(edge)
            onward = [other for other in at_edge[edge] if not used[other]]
            if not onward:
                return line
            piece = onward[0]

    lines = []
    # Lines that run off the map start at an edge with one piece.
    for edge, indexes in at_edge.items():
        if len(indexes) == 1 and not used[indexes[0]]:
            lines.append((walk(indexes[0], edge), False))
    # The pieces left over are closed rings.
    for index in range(len(pieces)):
        if not used[index]:
            lines.append((walk(index, pieces[index][0]), True))
    return lines


def thin(points: list[tuple[float, float]], gap: float) -> list[tuple[float, float]]:
    """Drop each point that sits too near the point before it.

    A line that passes near a corner of the grid makes two points almost on top
    of each other. That pair draws as a small kink.
    """
    kept = [points[0]]
    for point in points[1:-1]:
        if math.dist(point, kept[-1]) >= gap:
            kept.append(point)
    # Keep the last point, so a ring still ends where it starts.
    if math.dist(points[-1], kept[-1]) < gap and len(kept) > 1:
        kept.pop()
    kept.append(points[-1])
    return kept


def smooth_path(points: list[tuple[float, float]], closed: bool) -> str:
    """Round the corners. Each point pulls the curve, and the curve passes the midpoints."""

    def mid(a, b):
        return ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)

    def text(point):
        return f"{point[0]:.0f},{point[1]:.0f}"

    if closed:
        ring = points[:-1]
        if len(ring) < 3:
            return ""
        count = len(ring)
        path = [f"M{text(mid(ring[-1], ring[0]))}"]
        for index in range(count):
            path.append(f"Q{text(ring[index])} {text(mid(ring[index], ring[(index + 1) % count]))}")
        return "".join(path) + "Z"

    if len(points) < 3:
        return ""
    path = [f"M{text(points[0])}"]
    for index in range(1, len(points) - 1):
        path.append(f"Q{text(points[index])} {text(mid(points[index], points[index + 1]))}")
    path.append(f"L{text(points[-1])}")
    return "".join(path)


def main() -> None:
    grid = measure()
    low = min(min(row) for row in grid)
    high = max(max(row) for row in grid)
    step = (high - low) / (LEVELS + 1)

    paths = []
    for number in range(1, LEVELS + 1):
        level = low + step * number
        width = "1.7" if number % INDEX_EVERY == 0 else "0.9"
        for edges, closed in join(segments_at(grid, level)):
            points = thin([crossing(edge, grid, level) for edge in edges], gap=CELL * 0.6)
            d = smooth_path(points, closed)
            if d:
                paths.append(f'<path d="{d}" stroke-width="{width}"/>')

    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" '
        f'preserveAspectRatio="xMidYMid slice">'
        f'<g fill="none" stroke="{STROKE}" stroke-linejoin="round">' + "".join(paths) + "</g></svg>\n"
    )
    OUT.write_text(svg, encoding="utf-8", newline="\n")
    print(f"{len(paths)} lines at {LEVELS} levels, {len(svg):,} bytes")


if __name__ == "__main__":
    main()
