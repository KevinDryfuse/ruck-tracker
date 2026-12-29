"""The small pictures on a line of a list: the map of the route, then the first photos."""

import io
import re
import threading
from datetime import date

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import sketch, tiles
from app.models import Photo
from app.peek import ROOM, peeks, room_for_photos
from app.sketch import WIDTH, SmallMap, build_sketch, build_small_map, small_maps, warm_small_maps
from app.tiles import MAP_NAME, SMALL_PX, base_map, map_path, small_base_map, small_name
from tests.test_ingest import TOKEN, send
from tests.test_places import EAST, HOME, walk
from tests.test_route_pages import EDIT, TILE_URL, hike, share
from tests.test_tiles import GROUND, URL, FakeServer, tile_bytes

NO_GROUND = (0.0, 0.0, 0.0, 0.0)
SMALL_PICTURE = re.compile(r'<img class="peek-base" src="(/maps/[0-9a-f]{32}-s\.webp)"')


@pytest.fixture(autouse=True)
def forget():
    tiles.FAILED_AT.clear()
    tiles.WANTED.clear()
    sketch.SMALL_MAPS.clear()
    yield
    tiles.FAILED_AT.clear()
    tiles.WANTED.clear()
    sketch.SMALL_MAPS.clear()


@pytest.fixture
def server(monkeypatch):
    server = FakeServer()
    monkeypatch.setattr(tiles, "fetch_tile", server)
    return server


@pytest.fixture
def add_photos():
    """Return a function that gives a ruck some photos. The photos have no files."""

    def add(app, ruck_id: int, count: int, caption: str | None = None) -> list[str]:
        with app.state.open_session() as session:
            start = session.query(Photo).count()
            names = [f"{start + number:032x}" for number in range(count)]
            session.add_all(
                Photo(ruck_id=ruck_id, name=name, width=800, height=600, caption=caption, position=position)
                for position, name in enumerate(names)
            )
            session.commit()
        return names

    return add


def small_map(width: int, height: int) -> SmallMap:
    return SmallMap(width=width, height=height, lines=("0,0 1,1",), ground=NO_GROUND)


# ---------- The small picture of the real map ----------


def test_the_picture_comes_with_a_small_picture(tmp_path, server):
    name = base_map(GROUND, URL, tmp_path)

    small = small_base_map(GROUND, URL, tmp_path)

    assert small == small_name(name)
    assert MAP_NAME.fullmatch(small)
    with Image.open(map_path(tmp_path, name)) as large, Image.open(map_path(tmp_path, small)) as picture:
        assert picture.format == "WEBP"
        assert picture.width == SMALL_PX
        assert picture.width / picture.height == pytest.approx(large.width / large.height, rel=0.01)


def test_no_small_picture_before_a_person_opens_the_map(tmp_path, server):
    assert small_base_map(GROUND, URL, tmp_path) is None
    # The list asks the tile server for nothing.
    assert server.asked == []


def test_an_older_picture_gets_its_small_picture_from_the_list(tmp_path, server):
    name = base_map(GROUND, URL, tmp_path)
    asked = len(server.asked)
    map_path(tmp_path, small_name(name)).unlink()

    assert small_base_map(GROUND, URL, tmp_path) == small_name(name)
    assert map_path(tmp_path, small_name(name)) is not None
    assert len(server.asked) == asked


# ---------- The small map ----------


def test_the_small_map_shows_the_same_ground_as_the_map():
    route = walk(HOME, EAST, 4000)

    small = build_small_map(route, None)
    large = build_sketch(route, None, "no-such-folder")

    assert (small.width, small.height) == (WIDTH, large.height)
    assert small.ground == large.ground


def test_the_line_of_the_small_map_has_fewer_points():
    route = [*walk(HOME, 0.3, 3000), *walk(walk(HOME, 0.3, 3000)[-1][:2], 1.9, 3000)[1:]]

    small = build_small_map(route, None)
    large = build_sketch(route, None, "no-such-folder")

    assert len(small.lines) == len(large.lines) == 1
    assert 3 <= len(small.lines[0].split()) <= len(large.lines[0].split())
    # Whole numbers keep the page small.
    assert "." not in small.lines[0]


def test_the_small_map_holds_no_position():
    small = build_small_map(walk(HOME, EAST, 4000), None)

    assert "37." not in repr(small)


def test_no_small_map_for_a_route_that_is_too_short():
    assert build_small_map(walk(HOME, EAST, 15, step=5), None) is None


def test_the_small_map_leaves_off_the_hidden_ends():
    route = walk(HOME, EAST, 4000)
    circles = ((*HOME, 800.0), (*route[-1][:2], 800.0))

    small = build_small_map(route, circles)

    # The line starts and ends inside the drawing, away from its edges.
    first, last = small.lines[0].split()[0], small.lines[0].split()[-1]
    assert 0 < float(first.split(",")[0]) < float(last.split(",")[0]) < WIDTH
    assert build_small_map(route, ()) is None


def test_only_a_shared_route_has_a_small_map(make_app, client_for):
    app = make_app(ingest_token=TOKEN)
    client = client_for(app)
    send(client, hike())

    with app.state.open_session() as session:
        assert small_maps(session, [1], app.state.settings) == {}
    share(client)
    with app.state.open_session() as session:
        maps = small_maps(session, [1, 2], app.state.settings)

    assert list(maps) == [1]
    assert maps[1].base is None


# ---------- Room on the line ----------


def test_a_line_has_room_for_four_photos():
    assert room_for_photos(None) == ROOM == 4


def test_a_map_takes_the_room_of_one_photo_and_a_wide_map_of_two():
    assert room_for_photos(small_map(1000, 1000)) == 3
    assert room_for_photos(small_map(1000, 500)) == 2


def test_a_ruck_with_no_picture_has_no_peek(make_app, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 2), 4.0)

    with app.state.open_session() as session:
        assert peeks(session, session.query(sketch.Ruck).all(), app.state.settings) == {}


def test_the_peek_keeps_the_first_photos_in_their_order(make_app, add_ruck, add_photos):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 2), 4.0)
    names = add_photos(app, ruck_id, 6)

    with app.state.open_session() as session:
        peek = peeks(session, session.query(sketch.Ruck).all(), app.state.settings)[ruck_id]

    assert peek.map is None
    assert [photo.name for photo in peek.photos] == names[:4]
    assert peek.more == 2


# ---------- The lists ----------


def test_a_line_shows_the_first_photos_of_its_ruck(make_app, client_for, add_ruck, add_photos):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 2), 4.0)
    names = add_photos(app, ruck_id, 2, caption="Fog on the river.")

    for address in ("/", "/rucks?year=2027"):
        page = client_for(app).get(address).text

        assert page.count('<img class="peek-photo"') == 2
        assert f'src="/photos/{names[0]}-s.jpg" alt="Fog on the river."' in page
        assert 'loading="lazy"' in page
        assert "peek-more" not in page
        assert "peek-map" not in page


def test_a_line_counts_the_photos_it_leaves_out(make_app, client_for, add_ruck, add_photos):
    app = make_app()
    add_photos(app, add_ruck(app, date(2027, 1, 2), 4.0), 7)

    page = client_for(app).get("/").text

    assert page.count('<img class="peek-photo"') == 4
    assert '<span class="peek-more" aria-label="and 3 more photos">+3</span>' in page


def test_a_line_with_no_picture_stays_plain(make_app, client_for, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 2), 4.0)

    page = client_for(app).get("/").text

    assert 'class="line"' in page
    assert 'class="peek"' not in page


def test_the_photos_of_one_ruck_stay_on_its_line(make_app, client_for, add_ruck, add_photos):
    app = make_app()
    first = add_ruck(app, date(2027, 1, 2), 4.0)
    second = add_ruck(app, date(2027, 1, 3), 5.0)
    names = add_photos(app, first, 1)

    page = client_for(app).get("/").text

    newer, older = page.index(f'href="/rucks/{second}"'), page.index(f'href="/rucks/{first}"')
    assert newer < older < page.index(names[0])
    assert page.count("peek-photo") == 1


def test_a_line_shows_the_small_map_of_a_shared_route(make_app, client_for):
    app = make_app(ingest_token=TOKEN)
    client = client_for(app)
    send(client, hike())

    assert "peek-map" not in client.get("/").text
    share(client)

    for address in ("/", "/rucks"):
        page = client.get(address).text

        assert page.count('<span class="peek-map">') == 1
        assert page.count('<polyline class="peek-line"') == 1
        # With no tile server, the small map is the line alone.
        assert "peek-base" not in page
        assert "37.51" not in page
        assert "122.4" not in page


def test_the_small_map_lies_on_the_real_map_after_a_person_opened_the_map(make_app, client_for, monkeypatch):
    asked = []

    def fetch(address: str) -> bytes:
        asked.append(address)
        return tile_bytes((120, 120, 120))

    monkeypatch.setattr(tiles, "fetch_tile", fetch)
    client = client_for(make_app(ingest_token=TOKEN, map_tile_url=TILE_URL))
    send(client, hike())
    # The desk opens the form of the ruck. The form shows the map, so the app makes its picture.
    client.get(EDIT)
    share(client)
    seen = len(asked)
    assert seen > 0

    page = client.get("/").text

    address = SMALL_PICTURE.search(page).group(1)
    picture = client.get(address)
    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/webp"
    # The list asked the tile server for nothing.
    assert len(asked) == seen


def test_the_list_asks_the_tile_server_for_nothing(make_app, client_for, monkeypatch):
    asked = []
    monkeypatch.setattr(tiles, "fetch_tile", lambda address: asked.append(address) or tile_bytes((1, 2, 3)))
    app = make_app(ingest_token=TOKEN, map_tile_url=TILE_URL)
    client = client_for(app)
    send(client, hike())
    with app.state.open_session() as session:
        session.query(sketch.Route).update({"shared": True})
        session.commit()

    page = client.get("/rucks").text

    assert page.count('<span class="peek-map">') == 1
    # The page names the small picture. The browser asks for it when the line comes near the screen.
    assert SMALL_PICTURE.search(page)
    assert 'class="peek-base"' in page and 'loading="lazy"' in page
    assert asked == []


# ---------- The small picture, when a browser asks for it ----------


def is_blank(answer) -> bool:
    """True when the answer is the one clear pixel, and no cache keeps it."""
    with Image.open(io.BytesIO(answer.content)) as picture:
        size = picture.size
    return answer.status_code == 200 and answer.headers["cache-control"] == "no-store" and size == (1, 1)


def shared_in_a_list(make_app, client_for):
    """A client and the address of the small picture of one shared route. Nobody opened the map."""
    app = make_app(ingest_token=TOKEN, map_tile_url=TILE_URL)
    client = client_for(app)
    send(client, hike())
    with app.state.open_session() as session:
        session.query(sketch.Route).update({"shared": True})
        session.commit()
    return client, SMALL_PICTURE.search(client.get("/rucks").text).group(1)


def test_the_app_makes_the_small_picture_when_a_browser_asks(make_app, client_for, server):
    client, address = shared_in_a_list(make_app, client_for)
    assert server.asked == []

    picture = client.get(address)

    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/webp"
    assert "immutable" in picture.headers["cache-control"]
    assert len(server.asked) > 0


def test_the_app_makes_a_small_picture_one_time(make_app, client_for, server):
    client, address = shared_in_a_list(make_app, client_for)
    client.get(address)
    asked = len(server.asked)

    again = client.get(address)
    assert again.status_code == 200 and not is_blank(again)
    assert len(server.asked) == asked


def test_the_page_of_the_ruck_uses_the_tiles_of_the_list(make_app, client_for, server):
    client, address = shared_in_a_list(make_app, client_for)
    client.get(address)
    asked = len(server.asked)

    assert "/maps/" in client.get("/rucks/1").text
    assert len(server.asked) == asked


def test_no_small_picture_while_the_tile_server_is_out_of_reach(make_app, client_for, monkeypatch):
    def broken(address: str) -> bytes:
        raise OSError("no network")

    monkeypatch.setattr(tiles, "fetch_tile", broken)
    client, address = shared_in_a_list(make_app, client_for)

    assert is_blank(client.get(address))


def test_a_picture_gets_no_work_when_too_many_wait(make_app, client_for, server, monkeypatch):
    monkeypatch.setattr(tiles, "MOST_IN_WORK", 0)
    client, address = shared_in_a_list(make_app, client_for)

    assert is_blank(client.get(address))
    assert server.asked == []


def test_a_slow_picture_is_there_on_the_next_visit(make_app, client_for, monkeypatch):
    go = threading.Event()

    def slow(address: str) -> bytes:
        go.wait(timeout=10)
        return tile_bytes((9, 9, 9))

    monkeypatch.setattr(tiles, "fetch_tile", slow)
    monkeypatch.setattr(tiles, "WAIT_S", 0.05)
    client, address = shared_in_a_list(make_app, client_for)

    assert is_blank(client.get(address))
    work = list(tiles.IN_WORK.values())
    go.set()
    for each in work:
        assert each.result(timeout=10) is True

    assert not is_blank(client.get(address))


def test_no_picture_for_a_name_no_list_wants(make_app, client_for, server):
    client, address = shared_in_a_list(make_app, client_for)
    other = "/maps/" + "0" * 32 + "-s.webp"

    assert client.get(other).status_code == 404
    assert server.asked == []


def test_a_private_route_gets_no_small_picture(make_app, client_for, server):
    app = make_app(ingest_token=TOKEN, map_tile_url=TILE_URL)
    client = client_for(app)
    send(client, hike())

    assert "peek-base" not in client.get("/rucks").text
    assert tiles.WANTED == {}


# ---------- The small maps at the start of the app ----------


def two_hikes_one_shared(make_app, client_for):
    """An app with two rucks. Only the first route is shared."""
    app = make_app(ingest_token=TOKEN)
    client = client_for(app)
    send(client, hike())
    send(client, hike(id="a-second-hike", start="2027-01-02 07:00:00 -0500"))
    share(client)
    sketch.SMALL_MAPS.clear()
    return app


def test_warm_draws_the_small_map_of_each_shared_route(make_app, client_for):
    app = two_hikes_one_shared(make_app, client_for)

    count = warm_small_maps(app.state.open_session, app.state.settings)

    assert count == 1
    assert [key[1] for key in sketch.SMALL_MAPS] == [1]


def test_warm_goes_through_the_routes_in_batches(make_app, client_for):
    app = two_hikes_one_shared(make_app, client_for)
    with app.state.open_session() as session:
        for route in session.query(sketch.Route):
            route.shared = True
        session.commit()

    count = warm_small_maps(app.state.open_session, app.state.settings, batch=1)

    assert count == 2
    assert sorted(key[1] for key in sketch.SMALL_MAPS) == [1, 2]


def test_the_app_draws_the_small_maps_when_it_starts(make_app, client_for):
    app = two_hikes_one_shared(make_app, client_for)

    with TestClient(app):
        app.state.warm_up.join(timeout=10)

    assert [key[1] for key in sketch.SMALL_MAPS] == [1]


def test_a_failed_warm_up_does_not_stop_the_app(make_app, monkeypatch):
    def fail(*_):
        raise RuntimeError("no small maps")

    monkeypatch.setattr("app.main.warm_small_maps", fail)
    app = make_app()

    with TestClient(app) as client:
        app.state.warm_up.join(timeout=10)
        assert client.get("/healthz").status_code == 200
