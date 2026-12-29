from datetime import date
from zoneinfo import ZoneInfo

import pytest
from PIL import Image

from app.demo import TRAILHEAD, seed
from app.health import unpack_route
from app.models import Photo, Route, Ruck
from app.photos import large_file, photo_path, small_file
from app.places import all_places, circles_of, distance_m, is_hidden
from app.sketch import build_sketch

EASTERN = ZoneInfo("America/New_York")


def test_demo_fills_the_year_up_to_today(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        added = seed(session, 2027, date(2027, 3, 1), EASTERN)

    rucks = all_rucks(app)
    assert added == len(rucks)
    # About four days in five, over 60 days.
    assert 35 <= added <= 60
    assert min(ruck.local_date for ruck in rucks) >= date(2027, 1, 1)
    assert max(ruck.local_date for ruck in rucks) <= date(2027, 3, 1)


def test_demo_is_the_same_each_time(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 2, 1), EASTERN)
        first = [round(ruck.miles, 2) for ruck in session.query(Ruck).order_by(Ruck.id)]
        session.query(Ruck).delete()
        session.commit()
        # Forget the deleted rucks and their routes. The new ones get the same ids.
        session.expunge_all()
        seed(session, 2027, date(2027, 2, 1), EASTERN)

    assert [round(ruck.miles, 2) for ruck in all_rucks(app)] == first


def test_demo_makes_no_picture_with_no_photo_folder(make_app):
    app = make_app()

    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 2, 1), EASTERN)

        assert session.query(Photo).count() == 0


def test_demo_gives_some_rucks_made_up_pictures(make_app, tmp_path):
    app = make_app()
    folder = tmp_path / "demo-photos"

    with app.state.open_session() as session:
        added = seed(session, 2027, date(2027, 2, 1), EASTERN, folder)
        photos = session.query(Photo).all()
        with_pictures = {photo.ruck_id for photo in photos}

    assert 0 < len(with_pictures) < added
    for photo in photos:
        assert photo_path(folder, large_file(photo.name)) is not None
        assert photo_path(folder, small_file(photo.name)) is not None
    with Image.open(folder / large_file(photos[0].name)) as picture:
        assert picture.size == (photos[0].width, photos[0].height) == (960, 720)


def test_the_pictures_change_no_ruck_and_no_route(make_app, tmp_path):
    plain, pictured = make_app(), make_app(database_url=f"sqlite:///{(tmp_path / 'second.db').as_posix()}")

    def rows(app, folder):
        with app.state.open_session() as session:
            seed(session, 2027, date(2027, 2, 1), EASTERN, folder)
            return [(ruck.distance_m, ruck.title, ruck.route.points, ruck.route.shared) for ruck in session.query(Ruck)]

    assert rows(plain, None) == rows(pictured, tmp_path / "demo-photos")


def test_demo_adds_nothing_before_the_year(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        added = seed(session, 2027, date(2026, 12, 28), EASTERN)

    assert added == 0
    assert all_rucks(app) == []


def test_demo_gives_each_ruck_a_loop_from_the_trailhead(make_app, all_rucks):
    app = make_app()

    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 2, 1), EASTERN)
        routes = {route.ruck_id: unpack_route(route.points) for route in session.query(Route)}

    rucks = all_rucks(app)
    assert set(routes) == {ruck.id for ruck in rucks}
    for ruck in rucks:
        points = routes[ruck.id]
        assert distance_m(*points[0][:2], *TRAILHEAD) < 1
        assert distance_m(*points[-1][:2], *TRAILHEAD) < 1
        # The loop is about as long as the ruck.
        length = sum(distance_m(*a[:2], *b[:2]) for a, b in zip(points, points[1:], strict=False))
        assert length == pytest.approx(ruck.distance_m, rel=0.1)


def test_demo_shares_some_maps_and_each_one_hides_the_trailhead(make_app):
    app = make_app()

    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 3, 1), EASTERN)
        circles = circles_of(all_places(session))
        shared = [unpack_route(route.points) for route in session.query(Route).filter(Route.shared)]
        private = session.query(Route).filter(~Route.shared).count()

    assert shared and private
    assert len(circles) == 1
    assert is_hidden(circles, *TRAILHEAD)
    for points in shared:
        assert build_sketch(points, circles, "no-such-folder") is not None
