"""The map of a route on the desk and on the page of a ruck."""

import re
from datetime import date

import pytest
from sqlalchemy import delete, select

from app import tiles
from app.config import EDIT_AUTH_ACCESS
from app.models import HiddenPlace, Route
from app.places import EDGE_MARGIN_M, all_places, circles_of, depth_m
from tests.test_admin import GOOD
from tests.test_health import WORKOUT
from tests.test_ingest import TOKEN, send
from tests.test_places import EAST, HOME, walk
from tests.test_terrain import write_tile
from tests.test_tiles import tile_bytes

MAP = 'class="route-map"'
BOX = 'name="share_route" value="1"'
EDIT = "/admin/rucks/1/edit"
TILE_URL = "https://tiles.example/{z}/{x}/{y}.png"
# The address of the picture of the real map, in a page.
MAP_PICTURE = re.compile(r'<image class="route-base" href="(/maps/[0-9a-f]{32}\.webp)"')


@pytest.fixture(autouse=True)
def forget_failures():
    tiles.FAILED_AT.clear()
    yield
    tiles.FAILED_AT.clear()
PAGE = "/rucks/1"


def hike(metres: float = 4000.0, step: float = 20.0, **changes) -> dict:
    """A workout from the phone. Its route goes east from the test home."""
    route = [{"latitude": lat, "longitude": lon, "altitude": 0} for lat, lon, _, _ in walk(HOME, EAST, metres, step)]
    return {**WORKOUT, "route": route, **changes}


@pytest.fixture
def app(make_app):
    """An app that leaves the ground near each start and each end off its maps."""
    return make_app(ingest_token=TOKEN, hide_route_ends=True)


@pytest.fixture
def client(app, client_for):
    """A visitor at the desk. The import already brought in one ruck with a route."""
    client = client_for(app)
    assert send(client, hike()).json()["added"] == 1
    return client


def route_of(app) -> Route:
    with app.state.open_session() as session:
        return session.scalar(select(Route))


def share(client, **changes):
    return client.post(EDIT, data={**GOOD, "share_route": "1", **changes})


# ---------- The import ----------


def test_the_import_hides_both_ends_of_a_route(app, client):
    route = walk(HOME, EAST, 4000)

    with app.state.open_session() as session:
        circles = circles_of(all_places(session))

    assert depth_m(circles, route[0][0], route[0][1]) >= EDGE_MARGIN_M
    assert depth_m(circles, route[-1][0], route[-1][1]) >= EDGE_MARGIN_M


def test_a_route_that_comes_later_gets_its_ends_hidden_too(app, client_for):
    client = client_for(app)
    send(client, {key: value for key, value in hike().items() if key != "route"})
    with app.state.open_session() as session:
        assert all_places(session) == []

    send(client, hike())

    with app.state.open_session() as session:
        assert len(all_places(session)) == 2


def test_a_new_route_is_not_shared(app, client):
    assert route_of(app).shared is False


# ---------- The page of a ruck ----------


def test_the_page_shows_no_map_until_the_desk_shares_it(client):
    assert MAP not in client.get(PAGE).text


def test_the_box_on_the_form_puts_the_map_on_the_page(app, client):
    response = share(client)

    assert response.status_code == 303
    assert route_of(app).shared is True
    page = client.get(PAGE).text
    assert MAP in page
    assert page.count('<polyline class="route-line"') == 1
    assert "The map leaves off the ground near the start and the end." in page


def test_an_empty_box_takes_the_map_off_the_page(app, client):
    share(client)

    client.post(EDIT, data=GOOD)

    assert route_of(app).shared is False
    assert MAP not in client.get(PAGE).text


def test_the_page_holds_no_position(client):
    share(client)

    page = client.get(PAGE).text

    # The test home is at 37.5123, -122.4877.
    assert MAP in page
    assert "37.51" not in page
    assert "122.4" not in page


def test_the_map_has_contour_lines_when_the_terrain_file_is_there(app, client):
    write_tile(app.state.settings.terrain_dir)
    share(client)

    page = client.get(PAGE).text

    assert '<path class="contour' in page
    assert "feet of height." in page


def test_the_page_runs_no_script_and_has_no_style_attribute(client):
    share(client)

    page = client.get(PAGE).text

    assert "<script" not in page
    assert "style=" not in page


def test_no_map_when_the_hidden_places_are_gone(app, client):
    share(client)
    with app.state.open_session() as session:
        session.execute(delete(HiddenPlace))
        session.commit()

    # A shared route with no circle on its ends must not be drawn.
    assert MAP not in client.get(PAGE).text
    assert "This route has no map to show." in client.get(EDIT).text


# ---------- The form of the desk ----------


def test_the_form_shows_the_map_and_an_empty_box(client):
    form = client.get(EDIT).text

    assert MAP in form
    assert f"{BOX}>" in form
    assert "The route stays private until you tick this box." in form


def test_the_form_shows_a_ticked_box_for_a_shared_route(client):
    share(client)

    assert f"{BOX} checked>" in client.get(EDIT).text


def test_a_form_with_a_mistake_keeps_the_box_as_ticked(app, client):
    response = share(client, miles="")

    assert response.status_code == 422
    assert f"{BOX} checked>" in response.text
    assert route_of(app).shared is False


def test_a_ruck_typed_at_the_desk_has_no_route_part(make_app, client_for, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 2), 4.0)

    form = client_for(app).get(EDIT).text

    assert 'id="route"' not in form
    assert BOX not in form


def test_a_route_inside_a_hidden_place_has_no_map_to_show(app, client_for):
    client = client_for(app)
    send(client, hike(300))

    form = client.get(EDIT).text
    assert "This route has no map to show." in form
    assert MAP not in form
    assert BOX not in form

    share(client)
    assert MAP not in client.get(PAGE).text


# ---------- The whole route: the app as it comes ----------


@pytest.fixture
def open_app(make_app):
    """An app with the settings as they come. Its maps show the whole route."""
    return make_app(ingest_token=TOKEN)


@pytest.fixture
def open_client(open_app, client_for):
    client = client_for(open_app)
    assert send(client, hike()).json()["added"] == 1
    return client


def test_the_whole_route_stays_private_until_the_desk_shares_it(open_app, open_client):
    assert route_of(open_app).shared is False
    assert MAP not in open_client.get(PAGE).text


def test_the_page_shows_the_whole_route(open_client):
    share(open_client)

    page = open_client.get(PAGE).text

    assert page.count('<polyline class="route-line"') == 1
    assert "leaves off" not in page
    assert "left off" not in page


def test_the_page_of_the_whole_route_holds_no_position(open_client):
    share(open_client)

    page = open_client.get(PAGE).text

    assert MAP in page
    assert "37.51" not in page
    assert "122.4" not in page


def test_the_form_says_the_map_shows_all_of_the_route(open_client):
    form = open_client.get(EDIT).text

    assert MAP in form
    assert f"{BOX}>" in form
    assert "The map shows all of the route, from the start to the end." in form
    assert "never draws" not in form


def test_the_whole_route_needs_no_hidden_places(open_app, open_client):
    share(open_client)
    with open_app.state.open_session() as session:
        session.execute(delete(HiddenPlace))
        session.commit()

    assert MAP in open_client.get(PAGE).text


def test_the_import_makes_the_circles_in_each_case(open_app, open_client):
    # The circles are ready when the setting goes on later.
    with open_app.state.open_session() as session:
        assert len(all_places(session)) == 2


def test_a_short_route_has_no_map(open_app, client_for):
    client = client_for(open_app)
    send(client, hike(15, step=5))

    form = client.get(EDIT).text

    assert "This route is too short for a map." in form
    assert MAP not in form
    assert BOX not in form


# ---------- The real map ----------


@pytest.fixture
def map_client(make_app, client_for, monkeypatch):
    """A visitor at the desk of an app with a tile server. The server of the test gives grey tiles."""
    monkeypatch.setattr(tiles, "fetch_tile", lambda address: tile_bytes((120, 120, 120)))
    client = client_for(make_app(ingest_token=TOKEN, map_tile_url=TILE_URL))
    assert send(client, hike()).json()["added"] == 1
    return client


def test_the_page_puts_the_route_on_the_real_map(app, map_client):
    write_tile(app.state.settings.terrain_dir)
    share(map_client)

    page = map_client.get(PAGE).text

    assert MAP_PICTURE.search(page)
    assert page.count('<polyline class="route-line"') == 1
    # The real map takes the place of the contour lines.
    assert '<path class="contour' not in page
    assert "feet of height" not in page
    assert "Map: © OpenStreetMap contributors." in page


def test_the_site_serves_the_picture_of_the_real_map(map_client):
    share(map_client)
    address = MAP_PICTURE.search(map_client.get(PAGE).text).group(1)

    picture = map_client.get(address)

    assert picture.status_code == 200
    assert picture.headers["content-type"] == "image/webp"
    assert picture.headers["cache-control"].startswith("private")


def test_the_form_of_the_desk_shows_the_real_map(map_client):
    assert MAP_PICTURE.search(map_client.get(EDIT).text)


def test_the_page_with_the_real_map_holds_no_position(map_client):
    share(map_client)

    page = map_client.get(PAGE).text

    assert MAP_PICTURE.search(page)
    assert "37.51" not in page
    assert "122.4" not in page


def test_the_credit_links_to_openstreetmap_for_its_tiles(make_app, client_for, monkeypatch):
    monkeypatch.setattr(tiles, "fetch_tile", lambda address: tile_bytes((120, 120, 120)))
    client = client_for(make_app(ingest_token=TOKEN, map_tile_url=tiles.OSM_TILE_URL))
    send(client, hike())
    share(client)

    page = client.get(PAGE).text

    assert '<a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">© OpenStreetMap contributors</a>' in page


def test_the_page_keeps_the_contour_lines_when_the_tile_server_is_out_of_reach(make_app, client_for, monkeypatch):
    def broken(address: str) -> bytes:
        raise OSError("no network")

    monkeypatch.setattr(tiles, "fetch_tile", broken)
    app = make_app(ingest_token=TOKEN, map_tile_url=TILE_URL)
    write_tile(app.state.settings.terrain_dir)
    client = client_for(app)
    send(client, hike())
    share(client)

    page = client.get(PAGE).text

    assert MAP in page
    assert "/maps/" not in page
    assert '<path class="contour' in page
    assert "OpenStreetMap" not in page


def test_the_page_has_contour_lines_and_no_real_map_with_no_tile_server(open_client):
    share(open_client)

    assert "/maps/" not in open_client.get(PAGE).text


@pytest.mark.parametrize("name", ["nope.webp", "a" * 32 + ".webp", "salt"])
def test_no_picture_for_a_name_the_site_did_not_make(map_client, name):
    assert map_client.get(f"/maps/{name}").status_code == 404


def test_a_visitor_with_no_sign_in_cannot_share_a_route(make_app, client_for):
    app = make_app(edit_auth=EDIT_AUTH_ACCESS, ingest_token=TOKEN)
    client = client_for(app)
    send(client, hike())

    response = share(client)

    assert response.status_code == 403
    assert route_of(app).shared is False
    assert MAP not in client.get(PAGE).text


def test_deleting_a_ruck_keeps_its_hidden_places(app, client):
    client.post("/admin/rucks/1/delete")

    with app.state.open_session() as session:
        assert session.scalar(select(Route)) is None
        # The place is still a place. A later route from it stays hidden the same way.
        assert len(all_places(session)) == 2
