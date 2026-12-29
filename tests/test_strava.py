import json
import urllib.parse
from datetime import UTC, date, datetime

import pytest
from sqlalchemy import func, select

from app import ingest, strava
from app.health import unpack_route
from app.models import SOURCE_APPLE_HEALTH, SOURCE_STRAVA, Route, Ruck
from app.strava import DayLimit, Reply, Strava, StravaRefused
from app.units import miles_to_meters
from tests.test_terrain import hike_on_a_hill, north_from, write_tile

# The clock of each test. It is 100 seconds into a count of 15 minutes.
NOW = 9_000_100.0
TO_NEXT_COUNT = 900 - 100 + strava.WINDOW_MARGIN_S

FEW_USED = {"x-readratelimit-limit": "100,1000", "x-readratelimit-usage": "1,1"}


def activity(number: int, start: str, miles: float = 4.0, *, sport: str = "Hike", gps: bool = True, **more) -> dict:
    """One activity as Strava lists it. It has more in it than a ruck keeps."""
    return {
        "id": number,
        "name": "Night hike with a friend",
        "description": "Private words.",
        "sport_type": sport,
        "type": sport,
        "start_date": start,
        "distance": miles_to_meters(miles),
        "elapsed_time": 3600,
        "moving_time": 3500,
        "total_elevation_gain": 99.0,
        "average_heartrate": 120.5,
        "suffer_score": 40,
        "start_latlng": [37.7, -122.5] if gps else [],
        "map": {"summary_polyline": "abc" if gps else ""},
        **more,
    }


class FakeStrava:
    """Stand in for Strava. Keep each request."""

    def __init__(self, activities=(), routes=None):
        self.activities = list(activities)
        # The positions of each route, by the number of its activity.
        self.routes = routes or {}
        self.paths = []
        self.forms = []
        self.headers = dict(FEW_USED)
        self.refuse_keys = False
        self.next_refresh_token = "refresh-1"
        self.too_many = 0

    def __call__(self, request) -> Reply:
        url = urllib.parse.urlsplit(request.full_url)
        query = dict(urllib.parse.parse_qsl(url.query))
        self.paths.append(url.path)

        if url.path == "/oauth/token":
            self.forms.append(dict(urllib.parse.parse_qsl(request.data.decode())))
            if self.refuse_keys:
                return Reply(400, {}, b'{"message": "Bad Request"}')
            return self.answer({"access_token": "access-1", "refresh_token": self.next_refresh_token})

        if request.headers.get("Authorization") != "Bearer access-1":
            return Reply(401, {}, b"{}")
        if self.too_many:
            self.too_many -= 1
            return Reply(429, self.headers, b"{}")

        if url.path == "/api/v3/athlete/activities":
            after, before = int(query["after"]), int(query["before"])
            inside = [item for item in self.activities if after < strava.start_of(item).timestamp() < before]
            page, size = int(query["page"]), int(query["per_page"])
            return self.answer(inside[(page - 1) * size : page * size])

        number = int(url.path.split("/")[4])
        if number not in self.routes:
            return Reply(404, self.headers, b"{}")
        return self.answer({"latlng": {"data": [[point[0], point[1]] for point in self.routes[number]]}})

    def answer(self, content) -> Reply:
        return Reply(200, self.headers, json.dumps(content).encode())

    @property
    def route_requests(self) -> int:
        return sum(path.endswith("/streams") for path in self.paths)


@pytest.fixture
def app(make_app):
    return make_app()


def client(fake: FakeStrava, **more) -> tuple[Strava, list]:
    """A signed-in Strava that talks to the fake. Also return the list of its waits."""
    waits = []
    made = Strava("id-1", "secret-1", "refresh-1", send=fake, sleep=waits.append, clock=lambda: NOW, say=lambda _: None, **more)
    made.sign_in()
    return made, waits


def pull(app, fake: FakeStrava, year: int = 2025, **more) -> strava.Report:
    made, _ = client(fake)
    return strava.pull_year(app.state.open_session, app.state.settings, made, year, **more)


# ---------- The keys ----------


def test_sign_in_trades_the_refresh_token_for_an_access_token():
    fake = FakeStrava()

    made, _ = client(fake)

    assert fake.forms == [
        {"client_id": "id-1", "client_secret": "secret-1", "grant_type": "refresh_token", "refresh_token": "refresh-1"}
    ]
    assert made.access_token == "access-1"


def test_a_new_refresh_token_goes_to_the_file(tmp_path):
    fake = FakeStrava()
    fake.next_refresh_token = "refresh-2"
    token_file = tmp_path / "data" / strava.TOKEN_FILE

    client(fake, token_file=token_file)

    assert token_file.read_text(encoding="ascii") == "refresh-2"


def test_the_token_in_the_file_wins_over_the_token_in_the_settings(tmp_path):
    token_file = tmp_path / strava.TOKEN_FILE
    token_file.write_text("refresh-2\n", encoding="ascii")
    fake = FakeStrava()

    client(fake, token_file=token_file)

    assert fake.forms[0]["refresh_token"] == "refresh-2"


def test_an_unchanged_refresh_token_makes_no_file(tmp_path):
    token_file = tmp_path / strava.TOKEN_FILE

    client(FakeStrava(), token_file=token_file)

    assert not token_file.exists()


def test_refused_keys_stop_the_pull_and_the_message_has_no_secret():
    fake = FakeStrava()
    fake.refuse_keys = True

    with pytest.raises(StravaRefused) as problem:
        client(fake)

    assert "400" in str(problem.value)
    assert "secret-1" not in str(problem.value)
    assert "refresh-1" not in str(problem.value)


def test_an_old_access_token_gets_a_new_one():
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z")])
    made, _ = client(fake)
    made.access_token = "access-old"

    found = strava.list_activities(made, 0, 2_000_000_000)

    assert len(found) == 1
    assert len(fake.forms) == 2


# ---------- The limits ----------


def test_too_many_requests_waits_for_the_next_count():
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z")])
    fake.too_many = 1
    made, waits = client(fake)

    found = strava.list_activities(made, 0, 2_000_000_000)

    assert len(found) == 1
    assert waits == [TO_NEXT_COUNT]


def test_a_count_near_the_limit_waits_before_the_next_request():
    fake = FakeStrava()
    fake.headers = {"x-readratelimit-limit": "100,1000", "x-readratelimit-usage": "97,300"}
    made, waits = client(fake)

    made.get("/athlete/activities", "the list of activities", after=0, before=1, page=1, per_page=1)

    assert waits == [TO_NEXT_COUNT]


def test_a_spent_day_stops_the_next_request():
    fake = FakeStrava()
    fake.headers = {"x-readratelimit-limit": "100,1000", "x-readratelimit-usage": "5,997"}
    made, _ = client(fake)
    made.get("/athlete/activities", "the list of activities", after=0, before=1, page=1, per_page=1)

    with pytest.raises(DayLimit):
        made.get("/athlete/activities", "the list of activities", after=0, before=1, page=1, per_page=1)


def test_the_overall_count_is_used_when_the_read_count_is_absent():
    made, _ = client(FakeStrava())

    assert made.note_usage({"x-ratelimit-limit": "200,2000", "x-ratelimit-usage": "198,10"}) is True
    assert made.note_usage({"x-ratelimit-limit": "200,2000", "x-ratelimit-usage": "20,10"}) is False
    assert made.note_usage({}) is False


def test_a_refusal_names_the_thing_and_not_the_address():
    fake = FakeStrava()
    made, _ = client(fake)
    fake.__class__ = type("Broken", (FakeStrava,), {"__call__": lambda self, request: Reply(500, {}, b"{}")})

    with pytest.raises(StravaRefused, match="Strava answered 500 for a route."):
        made.get("/activities/77/streams", "a route", keys="latlng")


# ---------- What Strava gives ----------


def test_list_reads_each_page(monkeypatch):
    monkeypatch.setattr(strava, "PAGE_SIZE", 2)
    fake = FakeStrava([activity(number, f"2025-06-0{number}T12:00:00Z") for number in range(1, 6)])
    made, _ = client(fake)

    found = strava.list_activities(made, 0, 2_000_000_000)

    assert [item["id"] for item in found] == [1, 2, 3, 4, 5]
    # Three pages with activities, then one empty page.
    assert fake.paths.count("/api/v3/athlete/activities") == 4


def test_route_keeps_positions_only():
    streams = {"latlng": {"data": [[37.1234567, -122.7654321], [37.2, -122.8]]}}

    assert strava.read_route(streams) == ((37.123457, -122.765432, None, None), (37.2, -122.8, None, None))


@pytest.mark.parametrize("streams", [None, [], {}, {"latlng": None}, {"latlng": {"data": "x"}}])
def test_route_of_a_strange_answer_is_empty(streams):
    assert strava.read_route(streams) == ()


def test_route_drops_each_bad_position():
    streams = {"latlng": {"data": [[37.0, -122.0], [91.0, 0.0], [0.0, 181.0], ["a", 1], [1.0], None, [True, 2.0]]}}

    assert strava.read_route(streams) == ((37.0, -122.0, None, None),)


# ---------- The pull ----------


def test_pull_saves_a_ruck_the_same_as_the_import(make_app, settings, tmp_path):
    """The same hike through Apple Health and through Strava makes the same ruck."""
    write_tile(settings.terrain_dir)
    hike = hike_on_a_hill()
    through_health = make_app()
    ingest.store_workouts(through_health.state.open_session, through_health.state.settings, [hike])

    # A second database. In one database the second ruck is a known ruck.
    through_strava = make_app(database_url=f"sqlite:///{(tmp_path / 'second.db').as_posix()}")
    listed = activity(
        7, "2027-01-01T12:00:00Z", miles=4.25, elapsed_time=round(hike["duration"]), start_latlng=[37.7, -122.5]
    )
    report = pull(through_strava, FakeStrava([listed], {7: north_from(37.70, 30)}), year=2027)

    def saved(app) -> tuple:
        with app.state.open_session() as session:
            ruck = session.scalars(select(Ruck)).one()
            positions = [(point[0], point[1]) for point in unpack_route(ruck.route.points)]
            return (
                ruck.started_at,
                ruck.local_date,
                round(ruck.distance_m, 3),
                ruck.duration_s,
                ruck.elevation_gain_m,
                ruck.pack_weight_lb,
                ruck.shoes_id,
                ruck.title,
                ruck.log_entry,
                ruck.route.point_count,
                ruck.route.shared,
                positions,
            )

    assert report.added == 1
    assert saved(through_strava) == saved(through_health)
    assert saved(through_strava)[4] == pytest.approx(30, abs=3)


def test_pull_keeps_no_title_no_notes_and_no_heart_rate(app, all_rucks):
    pull(app, FakeStrava([activity(1, "2025-06-01T12:00:00Z")], {1: north_from(37.70, 30)}))

    (ruck,) = all_rucks(app)
    assert ruck.title is None
    assert ruck.log_entry is None
    assert ruck.heading == "Ruck"
    assert ruck.source == SOURCE_STRAVA
    assert ruck.source_id == "strava-1"
    # The desk asks for notes only on a new ruck from Apple Health.
    assert ruck.needs_notes is False
    assert ruck.pack_weight_lb == 45.0
    assert ruck.duration_s == 3600


def test_pull_takes_only_the_hikes_of_the_year_at_home(app, all_rucks):
    fake = FakeStrava(
        [
            # 10 pm on 31 December 2024 in New York.
            activity(1, "2025-01-01T03:00:00Z"),
            activity(2, "2025-06-01T12:00:00Z"),
            activity(3, "2025-06-02T12:00:00Z", sport="Run"),
            activity(4, "2025-06-03T12:00:00Z", sport="Walk"),
            # 10 pm on 31 December 2025 in New York.
            activity(5, "2026-01-01T03:00:00Z"),
            activity(6, "2026-06-01T12:00:00Z"),
        ]
    )

    report = pull(app, fake)

    # The list is a day wider than the year. Only the hike of June 2026 is outside it.
    assert report.listed == 5
    assert report.hikes == 2
    assert report.added == 2
    assert [(ruck.source_id, ruck.local_date) for ruck in all_rucks(app)] == [
        ("strava-2", date(2025, 6, 1)),
        ("strava-5", date(2025, 12, 31)),
    ]


def test_a_second_pull_adds_nothing_and_asks_for_no_route(app, all_rucks):
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z")], {1: north_from(37.70, 30)})
    pull(app, fake)
    asked = fake.route_requests

    report = pull(app, fake)

    assert report.added == 0
    assert report.known == 1
    assert fake.route_requests == asked == 1
    assert len(all_rucks(app)) == 1


def test_a_deleted_ruck_does_not_come_back(app, all_rucks):
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z")])
    pull(app, fake)
    with app.state.open_session() as session:
        session.delete(session.scalars(select(Ruck)).one())
        session.commit()

    report = pull(app, fake)

    assert report.known == 1
    assert all_rucks(app) == []


def test_a_hike_with_no_gps_has_no_route_and_no_climb(app, all_rucks):
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z", gps=False)])

    report = pull(app, fake)

    (ruck,) = all_rucks(app)
    assert fake.route_requests == 0
    assert ruck.elevation_gain_m is None
    assert (report.added, report.no_route, report.no_climb) == (1, 1, 1)
    with app.state.open_session() as session:
        assert session.scalar(select(func.count()).select_from(Route)) == 0


def test_a_route_stays_private(app):
    pull(app, FakeStrava([activity(1, "2025-06-01T12:00:00Z")], {1: north_from(37.70, 30)}))

    with app.state.open_session() as session:
        route = session.scalars(select(Route)).one()
        assert route.shared is False
        assert route.point_count == 11


def test_a_hike_with_no_distance_is_skipped(app, all_rucks):
    report = pull(app, FakeStrava([activity(1, "2025-06-01T12:00:00Z", miles=0.0, gps=False)]))

    assert (report.added, report.skipped) == (0, 1)
    assert all_rucks(app) == []


def test_a_ruck_from_apple_health_is_not_saved_twice(app, add_ruck, all_rucks):
    add_ruck(app, date(2025, 6, 1), 4.0, source=SOURCE_APPLE_HEALTH, source_id="health-1")
    with app.state.open_session() as session:
        session.scalars(select(Ruck)).one().started_at = datetime(2025, 6, 1, 12, 0, 30)
        session.commit()

    report = pull(app, FakeStrava([activity(1, "2025-06-01T12:00:00Z")]))

    assert (report.added, report.known) == (0, 1)
    assert len(all_rucks(app)) == 1


def test_a_spent_day_stops_the_pull_and_keeps_what_it_saved(app, all_rucks):
    fake = FakeStrava(
        [activity(1, "2025-06-01T12:00:00Z"), activity(2, "2025-06-02T12:00:00Z")],
        {1: north_from(37.70, 30), 2: north_from(37.70, 30)},
    )
    made, _ = client(fake)
    listed = strava.list_activities

    def list_then_spend_the_day(*args):
        found = listed(*args)
        fake.headers = {"x-readratelimit-limit": "100,1000", "x-readratelimit-usage": "5,997"}
        return found

    strava.list_activities = list_then_spend_the_day
    try:
        report = strava.pull_year(app.state.open_session, app.state.settings, made, 2025)
    finally:
        strava.list_activities = listed

    assert report.added == 1
    assert "tomorrow" in report.stopped
    assert [ruck.source_id for ruck in all_rucks(app)] == ["strava-1"]


def test_dry_run_counts_and_saves_nothing(app, all_rucks):
    fake = FakeStrava([activity(1, "2025-06-01T12:00:00Z")], {1: north_from(37.70, 30)})

    report = pull(app, fake, dry_run=True)

    assert (report.listed, report.hikes, report.added) == (1, 1, 0)
    assert fake.route_requests == 0
    assert all_rucks(app) == []


def test_moving_time_is_a_choice(app, all_rucks):
    pull(app, FakeStrava([activity(1, "2025-06-01T12:00:00Z", gps=False)]), time_key=strava.TIME_KEYS["moving"])

    assert all_rucks(app)[0].duration_s == 3500


def test_rucks_are_saved_oldest_first(app, all_rucks):
    fake = FakeStrava(
        [activity(2, "2025-06-02T12:00:00Z", gps=False), activity(1, "2025-06-01T12:00:00Z", gps=False)]
    )

    pull(app, fake)

    assert [ruck.source_id for ruck in all_rucks(app)] == ["strava-1", "strava-2"]


# ---------- The check against the import ----------


def test_compare_counts_the_numbers_that_agree(app, add_ruck):
    add_ruck(app, date(2025, 6, 1), 4.0, source=SOURCE_APPLE_HEALTH, source_id="health-1", duration_s=3600)
    add_ruck(app, date(2025, 6, 9), 4.0, source=SOURCE_APPLE_HEALTH, source_id="health-2", duration_s=10)
    add_ruck(app, date(2025, 6, 3), 4.0)
    with app.state.open_session() as session:
        for ruck in session.scalars(select(Ruck)):
            ruck.started_at = datetime.combine(ruck.local_date, datetime.min.time()).replace(hour=12)
        session.commit()
    made, _ = client(FakeStrava([activity(1, "2025-06-01T12:00:30Z"), activity(3, "2025-06-03T12:00:00Z")]))

    match = strava.compare(app.state.open_session, app.state.settings, made)

    assert (match.rucks, match.found) == (2, 1)
    assert (match.same_distance, match.same_elapsed, match.same_moving) == (1, 1, 0)


# ---------- The command ----------


def test_command_says_which_settings_are_missing(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{(tmp_path / 'none.db').as_posix()}")
    for name in ("STRAVA_CLIENT_ID", "STRAVA_CLIENT_SECRET", "STRAVA_REFRESH_TOKEN"):
        monkeypatch.delenv(name, raising=False)

    assert strava.main(["2025"]) == 1
    assert "STRAVA_REFRESH_TOKEN" in capsys.readouterr().out


def test_window_is_a_day_wider_than_the_year_at_home(settings):
    after, before = strava.year_window(2025, settings.tz)

    assert datetime.fromtimestamp(after, UTC) == datetime(2024, 12, 31, 5, 0, tzinfo=UTC)
    assert datetime.fromtimestamp(before, UTC) == datetime(2026, 1, 2, 5, 0, tzinfo=UTC)
