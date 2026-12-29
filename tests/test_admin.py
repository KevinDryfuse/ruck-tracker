from datetime import date

import pytest

from app.models import SOURCE_MANUAL

GOOD = {
    "date": "2027-01-01",
    "time": "06:15",
    "miles": "4.25",
    "duration": "1:12",
    "climb_ft": "410",
    "pack_lb": "35",
    "title": "Night loop",
    "log_entry": "Cold and clear.",
}

EDIT_ADDRESSES = ["/admin", "/admin/rucks/new", "/admin/rucks/1/edit"]


def test_new_form_starts_on_today(make_app, client_for):
    page = client_for(make_app(today=date(2027, 2, 3))).get("/admin/rucks/new").text

    assert "Add a ruck" in page
    assert 'name="date" type="date" value="2027-02-03"' in page


def test_new_form_offers_the_last_pack_weight(make_app, client_for, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 1), 3.0, pack_weight_lb=40.0)
    add_ruck(app, date(2027, 1, 2), 3.0)

    page = client_for(app).get("/admin/rucks/new").text

    assert 'name="pack_lb" type="text" value="40"' in page


def test_new_form_offers_the_pack_weight_setting_when_no_ruck_has_one(make_app, client_for):
    page = client_for(make_app()).get("/admin/rucks/new").text

    assert 'name="pack_lb" type="text" value="45"' in page


def test_new_form_leaves_the_pack_weight_empty_when_the_setting_is_zero(make_app, client_for):
    page = client_for(make_app(default_pack_lb=0)).get("/admin/rucks/new").text

    assert 'name="pack_lb" type="text" value=""' in page


def test_save_a_ruck(make_app, client_for, all_rucks):
    app = make_app()
    client = client_for(app)

    response = client.post("/admin/rucks/new", data=GOOD)

    (ruck,) = all_rucks(app)
    assert response.status_code == 303
    assert response.headers["location"] == f"/rucks/{ruck.id}"
    assert ruck.local_date == date(2027, 1, 1)
    assert ruck.miles == pytest.approx(4.25)
    assert ruck.source == SOURCE_MANUAL
    assert "Night loop" in client.get(response.headers["location"]).text


def test_bad_form_saves_nothing_and_shows_the_problem(make_app, client_for, all_rucks):
    app = make_app()

    response = client_for(app).post("/admin/rucks/new", data={**GOOD, "miles": "four"})

    assert response.status_code == 422
    assert "Give the miles as a number." in response.text
    assert 'value="four"' in response.text
    assert 'value="Night loop"' in response.text
    assert all_rucks(app) == []


def test_edit_a_ruck(make_app, client_for, add_ruck, all_rucks):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0, title="First title")
    client = client_for(app)

    form = client.get(f"/admin/rucks/{ruck_id}/edit").text
    response = client.post(f"/admin/rucks/{ruck_id}/edit", data={**GOOD, "title": "Better title", "miles": "5"})

    (ruck,) = all_rucks(app)
    assert 'value="First title"' in form
    assert response.status_code == 303
    assert ruck.title == "Better title"
    assert ruck.miles == pytest.approx(5.0)


def test_bad_edit_keeps_the_saved_ruck(make_app, client_for, add_ruck, all_rucks):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0, title="First title")

    response = client_for(app).post(f"/admin/rucks/{ruck_id}/edit", data={**GOOD, "date": ""})

    assert response.status_code == 422
    assert all_rucks(app)[0].title == "First title"


def test_delete_a_ruck(make_app, client_for, add_ruck, all_rucks):
    app = make_app()
    keep = add_ruck(app, date(2027, 1, 1), 3.0)
    gone = add_ruck(app, date(2027, 1, 2), 3.0)

    response = client_for(app).post(f"/admin/rucks/{gone}/delete")

    assert response.status_code == 303
    assert [ruck.id for ruck in all_rucks(app)] == [keep]


def test_desk_lists_rucks_with_edit_links(make_app, client_for, add_ruck):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0, title="Night loop")

    page = client_for(app).get("/admin").text

    assert "Night loop" in page
    assert f'href="/admin/rucks/{ruck_id}/edit"' in page


def test_missing_ruck_cannot_be_edited(make_app, client_for):
    client = client_for(make_app())

    assert client.get("/admin/rucks/999/edit").status_code == 404
    assert client.post("/admin/rucks/999/edit", data=GOOD).status_code == 404
    assert client.post("/admin/rucks/999/delete").status_code == 404


# ---------- Who gets in ----------


@pytest.mark.parametrize("address", EDIT_ADDRESSES)
def test_edit_pages_are_locked_until_sign_in_exists(locked_app, client_for, address):
    response = client_for(locked_app).get(address)

    assert response.status_code == 403
    assert "This gate is locked" in response.text


def test_locked_app_saves_nothing(locked_app, client_for, all_rucks):
    response = client_for(locked_app).post("/admin/rucks/new", data=GOOD)

    assert response.status_code == 403
    assert all_rucks(locked_app) == []


def test_locked_app_still_shows_the_public_pages(locked_app, client_for):
    client = client_for(locked_app)

    assert client.get("/").status_code == 200
    assert client.get("/rucks").status_code == 200


@pytest.mark.parametrize("header", ["cf-ray", "cf-connecting-ip"])
def test_local_mode_refuses_a_visitor_from_the_internet(make_app, client_for, all_rucks, header):
    # Local mode is left on by mistake and the tunnel is open. Cloudflare marks each request.
    app = make_app()
    marked = {header: "anything"}
    client = client_for(app)

    assert client.get("/admin", headers=marked).status_code == 403
    assert client.post("/admin/rucks/new", data=GOOD, headers=marked).status_code == 403
    assert all_rucks(app) == []


def test_form_from_a_different_website_is_refused(make_app, client_for, all_rucks):
    app = make_app()
    client = client_for(app)

    by_fetch_site = client.post("/admin/rucks/new", data=GOOD, headers={"sec-fetch-site": "cross-site"})
    by_origin = client.post("/admin/rucks/new", data=GOOD, headers={"origin": "https://evil.example"})

    assert by_fetch_site.status_code == 403
    assert by_origin.status_code == 403
    assert all_rucks(app) == []


def test_form_from_this_site_is_accepted(make_app, client_for):
    client = client_for(make_app())

    by_fetch_site = client.post("/admin/rucks/new", data=GOOD, headers={"sec-fetch-site": "same-origin"})
    by_origin = client.post("/admin/rucks/new", data=GOOD, headers={"origin": "http://testserver"})

    assert by_fetch_site.status_code == 303
    assert by_origin.status_code == 303


def test_edit_pages_are_not_cached_or_indexed(make_app, client_for):
    response = client_for(make_app()).get("/admin")

    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-robots-tag"] == "noindex"
