from datetime import date

import pytest
from sqlalchemy import func, select

from app import ingest
from app.health import unpack_route
from app.models import OUTCOME_RUCK, OUTCOME_SKIPPED, SOURCE_APPLE_HEALTH, HealthWorkout, Route
from tests.test_health import WORKOUT
from tests.test_terrain import hike_on_a_hill, write_tile

ADDRESS = "/ingest/apple-health"
TOKEN = "test-token-" + "x" * 30
GOOD_HEADERS = {"Authorization": f"Bearer {TOKEN}"}


def payload(*workouts) -> dict:
    return {"data": {"workouts": list(workouts)}}


@pytest.fixture
def app(make_app):
    return make_app(ingest_token=TOKEN)


@pytest.fixture
def client(app, client_for):
    return client_for(app)


def send(client, *workouts, headers=GOOD_HEADERS):
    return client.post(ADDRESS, json=payload(*workouts), headers=headers)


def health_workouts(app) -> list[HealthWorkout]:
    with app.state.open_session() as session:
        return list(session.scalars(select(HealthWorkout).order_by(HealthWorkout.id)))


def route_count(app) -> int:
    with app.state.open_session() as session:
        return session.scalar(select(func.count()).select_from(Route))


# ---------- Who may send ----------


def test_the_import_is_off_with_no_token_in_the_settings(make_app, client_for, all_rucks):
    app = make_app()

    response = send(client_for(app), WORKOUT)

    assert response.status_code == 503
    assert all_rucks(app) == []


def test_the_import_is_off_with_a_short_token(make_app, client_for):
    app = make_app(ingest_token="short")

    response = send(client_for(app), WORKOUT, headers={"Authorization": "Bearer short"})

    assert response.status_code == 503


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Authorization": ""},
        {"Authorization": "Bearer"},
        {"Authorization": "Bearer wrong-token-" + "x" * 30},
        {"Authorization": f"Basic {TOKEN}"},
        {"Authorization": TOKEN},
        {"X-Token": TOKEN},
    ],
)
def test_a_missing_or_wrong_token_is_refused(app, client, all_rucks, headers):
    response = send(client, WORKOUT, headers=headers)

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert all_rucks(app) == []
    assert health_workouts(app) == []


def test_the_token_never_shows_in_an_answer(client):
    refused = send(client, WORKOUT, headers={})
    saved = send(client, WORKOUT)

    assert TOKEN not in refused.text
    assert TOKEN not in saved.text


def test_the_import_works_through_cloudflare(client):
    # The phone reaches the app through the tunnel. Only the desk refuses that path in local mode.
    response = send(client, WORKOUT, headers={**GOOD_HEADERS, "cf-ray": "abc", "cf-connecting-ip": "203.0.113.9"})

    assert response.status_code == 200


def test_the_answer_stays_out_of_caches(client):
    response = send(client, WORKOUT)

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex"


def test_the_address_takes_only_a_post(client):
    assert client.get(ADDRESS, headers=GOOD_HEADERS).status_code == 405


# ---------- What a good import saves ----------


def test_a_hike_becomes_a_ruck(app, client, all_rucks):
    response = send(client, WORKOUT)

    assert response.status_code == 200
    assert response.json() == {"received": 1, "added": 1, "known": 0, "skipped": 0, "rejected": 0, "problems": []}

    (ruck,) = all_rucks(app)
    assert ruck.source == SOURCE_APPLE_HEALTH
    assert ruck.source_id == WORKOUT["id"]
    assert ruck.local_date == date(2027, 1, 1)
    assert ruck.miles == pytest.approx(4.25)
    assert ruck.duration_s == 4320
    assert ruck.climb_ft == pytest.approx(410)
    assert ruck.pack_weight_lb == 45
    assert ruck.title is None
    assert ruck.log_entry is None


def test_the_pack_weight_setting_can_leave_the_weight_empty(make_app, client_for, all_rucks):
    app = make_app(ingest_token=TOKEN, default_pack_lb=0)

    send(client_for(app), WORKOUT)

    (ruck,) = all_rucks(app)
    assert ruck.pack_weight_lb is None


# ---------- The climb ----------


def test_a_hike_with_no_climb_gets_it_from_the_terrain(app, client, all_rucks):
    write_tile(app.state.settings.terrain_dir)

    send(client, hike_on_a_hill())

    (ruck,) = all_rucks(app)
    assert ruck.elevation_gain_m == pytest.approx(30)
    assert health_workouts(app)[0].note is None


def test_the_climb_of_the_workout_wins_over_the_terrain(app, client, all_rucks):
    write_tile(app.state.settings.terrain_dir)

    send(client, {**hike_on_a_hill(), "elevationUp": {"qty": 410, "units": "ft"}})

    (ruck,) = all_rucks(app)
    assert ruck.climb_ft == pytest.approx(410)


def test_a_hike_off_the_terrain_files_has_no_climb_and_the_desk_says_why(app, client, all_rucks):
    send(client, hike_on_a_hill())

    (ruck,) = all_rucks(app)
    assert ruck.elevation_gain_m is None
    assert ruck.miles == pytest.approx(4.25)
    assert "No climb: the terrain file N37W123 is missing" in client.get("/admin").text


def test_a_hike_with_no_route_and_no_climb_has_no_note(app, client, all_rucks):
    send(client, {**hike_on_a_hill(), "route": []})

    (ruck,) = all_rucks(app)
    assert ruck.elevation_gain_m is None
    assert health_workouts(app)[0].note is None


def test_the_ruck_counts_toward_the_goal(client):
    send(client, WORKOUT)

    assert "4.25" in client.get("/rucks/1").text
    assert "Jan 1" in client.get("/rucks?year=2027").text


def test_the_same_workout_twice_makes_one_ruck(app, client, all_rucks):
    send(client, WORKOUT)

    again = send(client, WORKOUT)

    assert again.json()["added"] == 0
    assert again.json()["known"] == 1
    assert len(all_rucks(app)) == 1
    assert len(health_workouts(app)) == 1


def test_the_same_workout_twice_in_one_export_makes_one_ruck(app, client, all_rucks):
    response = send(client, WORKOUT, WORKOUT)

    assert response.json()["added"] == 1
    assert response.json()["known"] == 1
    assert len(all_rucks(app)) == 1


def test_a_second_import_keeps_the_edits_from_the_desk(app, client, all_rucks):
    send(client, WORKOUT)
    client.post(
        "/admin/rucks/1/edit",
        data={"date": "2027-01-01", "miles": "4.5", "pack_lb": "35", "title": "Night loop", "log_entry": "Cold."},
    )

    send(client, {**WORKOUT, "distance": {"qty": 9.9, "units": "mi"}})

    (ruck,) = all_rucks(app)
    assert ruck.miles == pytest.approx(4.5)
    assert ruck.pack_weight_lb == 35
    assert ruck.title == "Night loop"


def test_a_deleted_ruck_does_not_come_back(app, client, all_rucks):
    send(client, WORKOUT)
    client.post("/admin/rucks/1/delete")

    again = send(client, WORKOUT)

    assert again.json()["added"] == 0
    assert again.json()["known"] == 1
    assert all_rucks(app) == []


def test_one_bad_workout_does_not_stop_the_others(app, client, all_rucks):
    response = send(client, {"name": "Hiking"}, "not a workout", WORKOUT)

    assert response.status_code == 200
    assert response.json()["received"] == 3
    assert response.json()["rejected"] == 2
    assert response.json()["added"] == 1
    assert response.json()["problems"] == ["A workout has no id. Use export version 2.", "A workout is not an object."]
    assert len(all_rucks(app)) == 1


def test_the_answer_names_only_a_few_problems(client):
    response = send(client, *[{"name": "Hiking"}] * 9)

    assert response.json()["rejected"] == 9
    assert len(response.json()["problems"]) == ingest.MAX_PROBLEMS


# ---------- What is not a ruck ----------


def test_a_run_is_skipped_and_remembered(app, client, all_rucks):
    response = send(client, {**WORKOUT, "name": "Outdoor Run"})

    assert response.json()["skipped"] == 1
    assert all_rucks(app) == []
    (seen,) = health_workouts(app)
    assert seen.outcome == OUTCOME_SKIPPED
    assert seen.note == "Not a ruck type"
    assert seen.name == "Outdoor Run"


@pytest.mark.parametrize(
    ("distance", "note"),
    [
        (None, "No distance"),
        ({"qty": 0, "units": "mi"}, "No distance"),
        ({"qty": 150, "units": "mi"}, "More than 100 miles"),
    ],
)
def test_a_hike_with_no_usable_distance_is_skipped(app, client, all_rucks, distance, note):
    send(client, {**WORKOUT, "distance": distance})

    assert all_rucks(app) == []
    assert health_workouts(app)[0].note == note


def test_a_skipped_workout_becomes_a_ruck_after_the_types_change(make_app, client_for, all_rucks):
    walk = {**WORKOUT, "name": "Outdoor Walk"}
    send(client_for(make_app(ingest_token=TOKEN)), walk)

    app = make_app(ingest_token=TOKEN, ruck_workout_types=frozenset({"hiking", "walk"}))
    response = send(client_for(app), walk)

    assert response.json()["added"] == 1
    assert len(all_rucks(app)) == 1
    (seen,) = health_workouts(app)
    assert seen.outcome == OUTCOME_RUCK
    assert seen.note is None


# ---------- The route ----------


def test_the_route_is_saved(app, client):
    send(client, WORKOUT)

    with app.state.open_session() as session:
        route = session.scalars(select(Route)).one()
        assert route.ruck_id == 1
        assert route.point_count == 2
        assert unpack_route(route.points) == [[37.7749, -122.4194, 50.5, 5], [37.7751, -122.4196, 51.0, 10]]


def test_a_hike_with_no_route_saves_no_route(app, client, all_rucks):
    send(client, {**WORKOUT, "route": []})

    assert len(all_rucks(app)) == 1
    assert route_count(app) == 0


def test_a_route_that_comes_later_is_added(app, client):
    send(client, {**WORKOUT, "route": []})

    send(client, WORKOUT)

    assert route_count(app) == 1


def test_a_second_import_does_not_replace_the_route(app, client):
    send(client, WORKOUT)

    send(client, {**WORKOUT, "route": [{"latitude": 1.0, "longitude": 2.0}]})

    with app.state.open_session() as session:
        assert session.scalars(select(Route)).one().point_count == 2


def test_deleting_the_ruck_deletes_the_route(app, client):
    send(client, WORKOUT)

    client.post("/admin/rucks/1/delete")

    assert route_count(app) == 0


def test_no_public_page_shows_the_route_or_the_start_time(client):
    send(client, WORKOUT)

    for address in ["/", "/rucks", "/rucks?year=2027", "/rucks/1"]:
        page = client.get(address).text
        assert "37.77" not in page
        assert "122.41" not in page
        assert "07:00" not in page
        assert "7:00" not in page


# ---------- Bodies the import refuses ----------


def test_a_body_that_is_not_json_is_refused(client):
    response = client.post(ADDRESS, content=b"{not json", headers=GOOD_HEADERS)

    assert response.status_code == 400
    assert response.json() == {"detail": "The body is not JSON."}


def test_json_with_no_workouts_list_is_refused(client):
    response = client.post(ADDRESS, json=["Hiking"], headers=GOOD_HEADERS)

    assert response.status_code == 400
    assert response.json() == {"detail": "The JSON has no list of workouts."}


def test_an_export_with_no_workouts_is_fine(client):
    response = client.post(ADDRESS, json={"data": {"metrics": []}}, headers=GOOD_HEADERS)

    assert response.status_code == 200
    assert response.json()["received"] == 0


def test_a_large_body_is_refused(app, client, all_rucks, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_BODY", 100)

    response = send(client, WORKOUT)

    assert response.status_code == 413
    assert all_rucks(app) == []


def test_a_large_body_with_no_declared_size_is_refused(app, client, all_rucks, monkeypatch):
    monkeypatch.setattr(ingest, "MAX_BODY", 100)

    def chunks():
        for _ in range(4):
            yield b" " * 40

    response = client.post(ADDRESS, content=chunks(), headers=GOOD_HEADERS)

    assert response.status_code == 413
    assert all_rucks(app) == []


# ---------- The desk ----------


def test_the_desk_says_the_import_is_off(make_app, client_for):
    page = client_for(make_app()).get("/admin").text

    assert "The import is off." in page


def test_the_desk_says_the_import_waits_for_a_workout(client):
    page = client.get("/admin").text

    assert "No workout has come in yet." in page


def test_the_desk_lists_what_came_in(client):
    send(client, WORKOUT, {**WORKOUT, "id": "run-1", "name": "Outdoor Run"})

    page = client.get("/admin").text

    assert "From Apple Health" in page
    assert "Outdoor Run" in page
    assert "Not a ruck type" in page
    assert '<a href="/admin/rucks/1/edit">Ruck</a>' in page


def test_the_desk_asks_for_notes_on_a_ruck_from_the_watch(client):
    send(client, WORKOUT)

    assert '<a href="/admin/rucks/1/edit">Add notes</a>' in client.get("/admin").text

    client.post("/admin/rucks/1/edit", data={"date": "2027-01-01", "miles": "4.25", "log_entry": "Cold and clear."})

    assert '<a href="/admin/rucks/1/edit">Edit</a>' in client.get("/admin").text


def test_the_desk_marks_a_workout_whose_ruck_is_deleted(client):
    send(client, WORKOUT)
    client.post("/admin/rucks/1/delete")

    assert "Deleted" in client.get("/admin").text
