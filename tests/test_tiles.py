"""The real map under a route: tiles from a tile server, joined into one picture."""

import io

import pytest
from PIL import Image

from app import tiles
from app.tiles import MAP_NAME, MOST_PX, PAPER, TILE_PX, base_map, map_name, map_path, stitch, tone, world_px, zoom_for

URL = "https://tiles.example/{z}/{x}/{y}.png"
# A piece of ground about 3.5 km wide: north, west, south, east.
GROUND = (37.52, -122.52, 37.50, -122.48)


def tile_bytes(colour: tuple[int, int, int]) -> bytes:
    data = io.BytesIO()
    Image.new("RGB", (TILE_PX, TILE_PX), colour).save(data, "PNG")
    return data.getvalue()


class FakeServer:
    """A tile server for the tests. It gives a red or a blue tile, like a chess board, and lists each ask."""

    def __init__(self):
        self.asked = []

    def __call__(self, address: str) -> bytes:
        self.asked.append(address)
        x, y = (int(part) for part in address.removesuffix(".png").split("/")[-2:])
        return tile_bytes((255, 0, 0) if (x + y) % 2 == 0 else (0, 0, 255))


@pytest.fixture(autouse=True)
def forget_failures():
    tiles.FAILED_AT.clear()
    yield
    tiles.FAILED_AT.clear()


@pytest.fixture
def server(monkeypatch):
    server = FakeServer()
    monkeypatch.setattr(tiles, "fetch_tile", server)
    return server


def tile_count(ground=GROUND) -> int:
    zoom = zoom_for(ground)
    left, top = world_px(ground[0], ground[1], zoom)
    right, bottom = world_px(ground[2], ground[3], zoom)
    return (int(right // TILE_PX) - int(left // TILE_PX) + 1) * (int(bottom // TILE_PX) - int(top // TILE_PX) + 1)


# ---------- Where a position is on the map of the world ----------


def test_the_middle_of_the_world_is_the_middle_of_the_one_tile_at_zoom_zero():
    assert world_px(0, 0, 0) == pytest.approx((128, 128))


def test_west_is_left_and_north_is_up():
    assert world_px(0, -180, 0)[0] == pytest.approx(0)
    assert world_px(0, 180, 1)[0] == pytest.approx(512)
    assert world_px(38, -122, 10)[1] < world_px(37, -122, 10)[1]


def test_the_zoom_keeps_the_picture_at_the_most_pixels_wide_or_less():
    zoom = zoom_for(GROUND)
    width = world_px(GROUND[0], GROUND[3], zoom)[0] - world_px(GROUND[0], GROUND[1], zoom)[0]

    assert zoom == 15
    assert width <= MOST_PX < 2 * width


def test_a_small_piece_of_ground_stops_at_the_deepest_zoom():
    assert zoom_for((37.5001, -122.5001, 37.5, -122.5)) == tiles.MAX_ZOOM


# ---------- The picture ----------


def test_the_picture_is_the_piece_of_ground_cut_from_the_tiles(tmp_path, server):
    name = base_map(GROUND, URL, tmp_path)

    assert MAP_NAME.fullmatch(name)
    zoom = zoom_for(GROUND)
    left, top = world_px(GROUND[0], GROUND[1], zoom)
    right, bottom = world_px(GROUND[2], GROUND[3], zoom)
    with Image.open(map_path(tmp_path, name)) as picture:
        assert picture.format == "WEBP"
        assert picture.size == pytest.approx((right - left, bottom - top), abs=1)


def test_the_app_asks_for_each_tile_under_the_ground_one_time(tmp_path, server):
    base_map(GROUND, URL, tmp_path)

    assert len(server.asked) == len(set(server.asked)) == tile_count()
    assert all(address.startswith("https://tiles.example/15/") for address in server.asked)


def test_the_second_ask_for_a_picture_asks_the_server_for_nothing(tmp_path, server):
    first = base_map(GROUND, URL, tmp_path)
    asked = len(server.asked)

    assert base_map(GROUND, URL, tmp_path) == first
    assert len(server.asked) == asked


def test_the_tiles_stay_on_the_disk_for_the_next_picture(tmp_path, server):
    name = base_map(GROUND, URL, tmp_path)
    asked = len(server.asked)
    map_path(tmp_path, name).unlink()

    assert base_map(GROUND, URL, tmp_path) == name
    assert len(server.asked) == asked


def test_each_tile_is_in_its_place(tmp_path):
    picture = stitch(GROUND, URL, tmp_path, FakeServer())

    zoom = zoom_for(GROUND)
    left, top = world_px(GROUND[0], GROUND[1], zoom)
    # The first pixel is in the first tile. One tile to the right, or one tile down, is the other colour.
    first = picture.getpixel((0, 0))
    across = picture.getpixel((TILE_PX, 0))
    down = picture.getpixel((0, TILE_PX))
    assert across == down != first
    # One pixel past the edge of the first tile, the colour changes.
    edge = TILE_PX - round(left % TILE_PX)
    assert picture.getpixel((edge - 2, 0)) == first
    assert picture.getpixel((edge + 2, 0)) == across


def test_the_picture_takes_the_colour_of_the_paper():
    white = Image.new("RGB", (2, 2), (255, 255, 255))

    assert tone(white).getpixel((0, 0)) == PAPER


# ---------- The name of a picture ----------


def test_the_same_ground_has_the_same_name_and_other_ground_has_another(tmp_path):
    other = (GROUND[0] + 0.001, *GROUND[1:])

    assert map_name(GROUND, URL, tmp_path) == map_name(GROUND, URL, tmp_path)
    assert map_name(GROUND, URL, tmp_path) != map_name(other, URL, tmp_path)


def test_no_one_can_work_out_the_name_from_the_ground(tmp_path):
    # Each folder has its own random bytes in the name.
    assert map_name(GROUND, URL, tmp_path / "a") != map_name(GROUND, URL, tmp_path / "b")


@pytest.mark.parametrize("name", ["salt", "../salt", "a" * 32 + ".png", "A" * 32 + ".webp", "a" * 31 + ".webp", ""])
def test_a_bad_name_gives_no_file(tmp_path, server, name):
    base_map(GROUND, URL, tmp_path)

    assert map_path(tmp_path, name) is None


def test_a_good_name_with_no_picture_gives_no_file(tmp_path):
    assert map_path(tmp_path, "a" * 32 + ".webp") is None


# ---------- When the tile server is out of reach ----------


def test_no_picture_when_the_tile_server_is_out_of_reach(tmp_path, monkeypatch):
    asks = []

    def broken(address: str) -> bytes:
        asks.append(address)
        raise OSError("no network")

    monkeypatch.setattr(tiles, "fetch_tile", broken)

    assert base_map(GROUND, URL, tmp_path) is None
    asked = len(asks)
    assert asked > 0
    # The app waits before the next try.
    assert base_map(GROUND, URL, tmp_path) is None
    assert len(asks) == asked


def test_the_app_tries_again_after_the_wait(tmp_path, monkeypatch, server):
    tiles.FAILED_AT[URL] = tiles.time.monotonic() - tiles.RETRY_AFTER_S - 1

    assert base_map(GROUND, URL, tmp_path) is not None


def test_an_answer_that_is_not_a_picture_is_not_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(tiles, "fetch_tile", lambda address: b"<html>blocked</html>")

    assert base_map(GROUND, URL, tmp_path) is None
    assert not list(tmp_path.rglob("*.png"))


def test_a_picture_that_needs_too_many_tiles_is_refused(tmp_path, server, monkeypatch):
    monkeypatch.setattr(tiles, "MAX_TILES", 3)

    assert base_map(GROUND, URL, tmp_path) is None
    assert server.asked == []
