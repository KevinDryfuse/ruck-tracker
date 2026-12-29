"""A real map under the map of a route.

A tile server cuts the map of the world into square pictures, 256 pixels wide.
It names each tile by a zoom level, a column and a row. This module gets the
tiles under a piece of ground, joins them, cuts out the piece, and saves it as
one picture.

The app gets a tile only when a person opens a map that needs it. It keeps
each tile on the disk, so it asks the server for a tile one time.

The server sees which tiles the app asks for. It does not see the route.
"""

from __future__ import annotations

import hashlib
import io
import logging
import math
import re
import secrets
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageChops, ImageEnhance

log = logging.getLogger(__name__)

# The tiles of the OpenStreetMap project. Its rules: https://operations.osmfoundation.org/policies/tiles/
OSM_TILE_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
OSM_CREDIT = "© OpenStreetMap contributors"
OSM_CREDIT_URL = "https://www.openstreetmap.org/copyright"

# The tile server must know which program asks. The name holds no personal detail.
USER_AGENT = "ruck-tracker/1.0 (a personal ruck journal)"

TILE_PX = 256
# The deepest zoom level to ask for.
MAX_ZOOM = 19
# The picture is this many pixels wide at the most. The zoom level follows from it.
MOST_PX = 1600
# Refuse a picture that needs more tiles than this.
MAX_TILES = 100
# How many tiles to get at the same time.
FETCHES = 4
TIMEOUT_S = 10
MAX_TILE_BYTES = 1_000_000
# After a failure, wait this long before the next try. Seconds.
RETRY_AFTER_S = 300

# The paper of the site. The picture takes a little of its colour, so the map fits the page.
PAPER = (251, 246, 230)
# How much of its colour the picture keeps.
COLOUR_KEPT = 0.8
# Change this to make each picture again, after a change to how a picture looks.
LOOK = "1"

# A list of rucks shows a small picture. It is this many pixels wide at the most.
SMALL_PX = 360

# The files of a picture: 32 hex characters, then ".webp" or "-s.webp".
MAP_NAME = re.compile(r"[0-9a-f]{32}(-s)?\.webp")

# A piece of ground: the latitude of its north edge, the longitude of its west edge,
# the latitude of its south edge, and the longitude of its east edge.
Ground = tuple[float, float, float, float]
# Gets the bytes of one tile from its address.
Fetch = Callable[[str], bytes]

# When the last try failed, for each tile server.
FAILED_AT: dict[str, float] = {}


def world_px(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    """Where a position is on the map of the world at a zoom level, in pixels from the top left."""
    size = TILE_PX * 2**zoom
    x = (lon + 180) / 360 * size
    y = (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2 * size
    return x, y


def zoom_for(ground: Ground) -> int:
    """The deepest zoom level that keeps the picture of this ground at MOST_PX wide or less."""
    north, west, _, east = ground
    width_at_zero = world_px(north, east, 0)[0] - world_px(north, west, 0)[0]
    if width_at_zero <= 0:
        return MAX_ZOOM
    return max(0, min(MAX_ZOOM, math.floor(math.log2(MOST_PX / width_at_zero))))


def fetch_tile(address: str) -> bytes:
    """Get one tile from the tile server."""
    request = urllib.request.Request(address, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_S) as response:
        return response.read(MAX_TILE_BYTES + 1)


def write_whole(path: Path, data: bytes) -> None:
    """Write a file in one move. A reader never sees half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_name(f"{path.name}.{secrets.token_hex(4)}.part")
    part.write_bytes(data)
    part.replace(path)


def tile_file(folder: Path, url: str, zoom: int, x: int, y: int) -> Path:
    """Where the app keeps one tile. Each tile server has its own folder."""
    server = hashlib.sha256(url.encode()).hexdigest()[:8]
    return folder / "tiles" / server / str(zoom) / str(x) / f"{y}.png"


def get_tile(folder: Path, url: str, zoom: int, x: int, y: int, fetch: Fetch) -> Image.Image:
    """Read one tile from the disk. Get it from the tile server the first time."""
    path = tile_file(folder, url, zoom, x, y)
    if not path.exists():
        data = fetch(url.format(z=zoom, x=x, y=y))
        if len(data) > MAX_TILE_BYTES:
            raise ValueError("The tile is too large.")
        # Keep the file only when it is a picture.
        Image.open(io.BytesIO(data)).verify()
        write_whole(path, data)

    with Image.open(path) as tile:
        picture = tile.convert("RGB")
    if picture.size != (TILE_PX, TILE_PX):
        picture = picture.resize((TILE_PX, TILE_PX))
    return picture


def tone(picture: Image.Image) -> Image.Image:
    """Take some colour out of the picture and lay it on the paper of the site."""
    softer = ImageEnhance.Color(picture).enhance(COLOUR_KEPT)
    return ImageChops.multiply(softer, Image.new("RGB", picture.size, PAPER))


def stitch(ground: Ground, url: str, folder: Path, fetch: Fetch) -> Image.Image:
    """Join the tiles under a piece of ground and cut out the piece."""
    north, west, south, east = ground
    zoom = zoom_for(ground)
    left, top = world_px(north, west, zoom)
    right, bottom = world_px(south, east, zoom)

    columns = range(int(left // TILE_PX), int(right // TILE_PX) + 1)
    rows = range(int(top // TILE_PX), int(bottom // TILE_PX) + 1)
    last = 2**zoom - 1
    if not (0 <= columns[0] and columns[-1] <= last and 0 <= rows[0] and rows[-1] <= last):
        raise ValueError("The ground is off the map of the world.")
    if len(columns) * len(rows) > MAX_TILES:
        raise ValueError("The picture needs too many tiles.")

    wanted = [(x, y) for y in rows for x in columns]
    with ThreadPoolExecutor(max_workers=FETCHES) as pool:
        tiles = list(pool.map(lambda spot: get_tile(folder, url, zoom, spot[0], spot[1], fetch), wanted))

    sheet = Image.new("RGB", (len(columns) * TILE_PX, len(rows) * TILE_PX))
    for (x, y), tile in zip(wanted, tiles, strict=True):
        sheet.paste(tile, ((x - columns[0]) * TILE_PX, (y - rows[0]) * TILE_PX))

    corner_x, corner_y = columns[0] * TILE_PX, rows[0] * TILE_PX
    box = (round(left - corner_x), round(top - corner_y), round(right - corner_x), round(bottom - corner_y))
    return tone(sheet.crop(box))


@lru_cache(maxsize=8)
def salt(folder: Path) -> bytes:
    """Random bytes that this folder keeps. They make the name of a picture impossible to guess."""
    path = folder / "salt"
    if not path.exists():
        folder.mkdir(parents=True, exist_ok=True)
        try:
            with path.open("xb") as file:
                file.write(secrets.token_bytes(32))
        except FileExistsError:
            # A different request made the file first.
            pass
    return path.read_bytes()


def map_name(ground: Ground, url: str, folder: Path) -> str:
    """The file name of the picture of a piece of ground. The name does not give the ground."""
    text = "|".join([*(f"{number:.7f}" for number in ground), url, LOOK])
    return hashlib.sha256(salt(folder) + text.encode()).hexdigest()[:32] + ".webp"


def small_name(name: str) -> str:
    """The file name of the small picture, from the file name of the picture."""
    return name.removesuffix(".webp") + "-s.webp"


def save_small(picture: Image.Image, path: Path) -> None:
    small = picture.copy()
    small.thumbnail((SMALL_PX, 4 * SMALL_PX), Image.Resampling.LANCZOS)
    data = io.BytesIO()
    small.save(data, "WEBP", quality=80)
    write_whole(path, data.getvalue())


def map_path(folder: Path, name: str) -> Path | None:
    """The file of a picture, by its name. None when there is no such picture."""
    if not MAP_NAME.fullmatch(name):
        return None
    path = folder / "maps" / name
    return path if path.is_file() else None


def base_map(ground: Ground, url: str, folder: Path) -> str | None:
    """Make the picture of the real map of a piece of ground. Return its file name.

    Return None when the tile server is out of reach. The page then shows the contour lines.
    """
    name = map_name(ground, url, folder)
    path = folder / "maps" / name
    if path.exists():
        return name
    if time.monotonic() - FAILED_AT.get(url, -math.inf) < RETRY_AFTER_S:
        return None

    try:
        picture = stitch(ground, url, folder, fetch_tile)
    except Exception as error:  # A map picture must never break a page.
        FAILED_AT[url] = time.monotonic()
        # Name the kind of failure only. The address of a tile says where the route is.
        log.warning("The map tiles are out of reach: %s", type(error).__name__)
        return None

    data = io.BytesIO()
    picture.save(data, "WEBP", quality=85)
    write_whole(path, data.getvalue())
    save_small(picture, path.with_name(small_name(name)))
    return name


def small_base_map(ground: Ground, url: str, folder: Path) -> str | None:
    """The file name of the small picture of a piece of ground. None until the picture is there.

    This asks the tile server for nothing, so a list can ask for the small picture of each line.
    base_map makes the picture when a person opens the map.
    """
    name = map_name(ground, url, folder)
    large = folder / "maps" / name
    small = large.with_name(small_name(name))
    if small.exists():
        return small.name
    if not large.exists():
        return None
    # The picture is older than the small pictures. Make the small one from it.
    try:
        with Image.open(large) as picture:
            save_small(picture.convert("RGB"), small)
    except OSError:
        return None
    return small.name
