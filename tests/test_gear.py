"""Gear: the miles on each pair of shoes, the desk pages, and the gear page."""

from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from app import gear
from app.demo import seed
from app.forms import blank_gear_form, gear_form_for, parse_gear_form, parse_ruck_form
from app.models import KIND_OTHER, KIND_PACK, KIND_SHOES, Gear
from tests.test_health import WORKOUT
from tests.test_ingest import GOOD_HEADERS, TOKEN, payload

RUCK = {
    "date": "2027-01-05",
    "miles": "4",
    "pack_lb": "45",
}

SHOES = {
    "kind": "shoes",
    "name": "Trail shoes",
    "note": "Wide and flat.",
    "started_on": "2027-01-01",
    "retired_on": "",
    "weight_lb": "",
    "start_miles": "120",
    "life_miles": "500",
    "worn_now": "1",
}

GEAR_ADDRESSES = ["/admin/gear", "/admin/gear/new", "/admin/gear/1/edit"]

EASTERN = ZoneInfo("America/New_York")


def shelf_of(app) -> gear.Shelf:
    with app.state.open_session() as session:
        return gear.build_shelf(session)


# ---------- The miles on a pair ----------


def test_a_pair_counts_the_miles_of_its_rucks(make_app, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(app, start_miles=100.0)
    other_id = add_gear(app, "Road shoes")
    add_ruck(app, date(2027, 1, 1), 4.0, shoes_id=pair_id)
    add_ruck(app, date(2027, 1, 3), 6.5, shoes_id=pair_id)
    add_ruck(app, date(2027, 1, 2), 3.0, shoes_id=other_id)
    add_ruck(app, date(2027, 1, 4), 9.0)

    pairs = {pair.gear.id: pair for pair in shelf_of(app).pairs}

    assert pairs[pair_id].wear.rucks == 2
    assert pairs[pair_id].wear.miles == pytest.approx(10.5)
    assert pairs[pair_id].wear.last_day == date(2027, 1, 3)
    assert pairs[pair_id].miles == pytest.approx(110.5)
    assert pairs[other_id].miles == pytest.approx(3.0)


def test_a_pair_with_no_ruck_has_the_miles_from_before_the_log(make_app, add_gear):
    app = make_app()
    add_gear(app, start_miles=75.0)

    (pair,) = shelf_of(app).pairs

    assert pair.wear.rucks == 0
    assert pair.wear.last_day is None
    assert pair.miles == 75.0


def test_a_pair_knows_the_miles_it_has_left():
    pair = gear.Pair(Gear(start_miles=100.0, life_miles=500.0), gear.Wear(rucks=3, miles=25.0))

    assert pair.miles_left == 375.0
    assert pair.life_share == 25.0


def test_a_pair_past_its_life_fills_the_meter_and_no_more():
    pair = gear.Pair(Gear(start_miles=490.0, life_miles=500.0), gear.Wear(rucks=3, miles=25.0))

    assert pair.miles_left == -15.0
    assert pair.life_share == 100.0


def test_a_pair_with_no_life_set_has_no_meter():
    pair = gear.Pair(Gear(start_miles=10.0), gear.Wear())

    assert pair.miles_left is None
    assert pair.life_share is None


# ---------- The shelf ----------


def test_the_shelf_keeps_gear_in_use_apart_from_retired_gear(make_app, add_gear):
    app = make_app()
    old = add_gear(app, "Old pair", retired_on=date(2027, 2, 1))
    now = add_gear(app, "New pair", worn_now=True)
    pack = add_gear(app, "The pack", kind=KIND_PACK)
    lamp = add_gear(app, "Headlamp", kind=KIND_OTHER)
    gone = add_gear(app, "Old pack", kind=KIND_PACK, retired_on=date(2027, 1, 1))

    shelf = shelf_of(app)

    assert [pair.gear.id for pair in shelf.pairs] == [now]
    assert [item.id for item in shelf.items] == [pack, lamp]
    assert [pair.gear.id for pair in shelf.retired_pairs] == [old]
    assert [item.id for item in shelf.retired_items] == [gone]
    assert not shelf.empty


def test_the_pair_worn_now_leads_and_then_the_newest_first_day(make_app, add_gear):
    app = make_app()
    first = add_gear(app, "First", started_on=date(2026, 5, 1))
    second = add_gear(app, "Second", started_on=date(2027, 1, 1))
    worn = add_gear(app, "Worn", started_on=date(2026, 9, 1), worn_now=True)

    assert [pair.gear.id for pair in shelf_of(app).pairs] == [worn, second, first]


def test_an_empty_shelf(make_app):
    shelf = shelf_of(make_app())

    assert shelf.empty
    assert shelf.pack.now_lb is None
    assert shelf.pack.heaviest is None
    assert shelf.pack.ton_miles == 0


def test_pack_weights_alone_fill_the_shelf(make_app, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 1), 4.0, pack_weight_lb=45.0)

    assert not shelf_of(app).empty


def test_the_pack_numbers(make_app, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 1), 10.0, pack_weight_lb=50.0)
    heavy = add_ruck(app, date(2027, 1, 2), 4.0, pack_weight_lb=50.0)
    add_ruck(app, date(2027, 1, 3), 10.0, pack_weight_lb=40.0)
    add_ruck(app, date(2027, 1, 4), 99.0)

    pack = shelf_of(app).pack

    # The newest ruck has no weight. The one before it has.
    assert pack.now_lb == 40.0
    # Two rucks share the heaviest pack. The newer one stands for it.
    assert pack.heaviest.id == heavy
    # 500 + 200 + 400 pound-miles. A ruck with no weight adds nothing.
    assert pack.ton_miles == pytest.approx(1100 / 2000)


# ---------- The pair of a ruck ----------


def test_a_new_ruck_gets_the_pair_worn_now(make_app, add_gear):
    app = make_app()
    add_gear(app, "Spare pair")
    worn = add_gear(app, "Worn pair", worn_now=True, started_on=date(2027, 1, 10))

    with app.state.open_session() as session:
        assert gear.pair_for_day(session, date(2027, 1, 10)).id == worn
        # The pair was not on a foot yet.
        assert gear.pair_for_day(session, date(2027, 1, 9)) is None


def test_no_pair_is_worn_now(make_app, add_gear):
    app = make_app()
    add_gear(app, "Spare pair")
    add_gear(app, "Old pair", worn_now=True, retired_on=date(2027, 1, 1))

    with app.state.open_session() as session:
        assert gear.pair_for_day(session, date(2027, 3, 1)) is None


def test_a_ruck_can_have_a_pair_in_use_or_the_pair_it_has(make_app, add_gear):
    app = make_app()
    in_use = add_gear(app, "In use")
    retired = add_gear(app, "Retired", retired_on=date(2027, 1, 1))
    add_gear(app, "The pack", kind=KIND_PACK)

    with app.state.open_session() as session:
        assert [pair.id for pair in gear.pairs_to_pick(session)] == [in_use]
        assert [pair.id for pair in gear.pairs_to_pick(session, keep_id=retired)] == [in_use, retired]


def test_the_ruck_form_takes_a_pair_from_the_list():
    assert parse_ruck_form({**RUCK, "shoes": "7"}, EASTERN, {7, 8}).data.shoes_id == 7
    assert parse_ruck_form({**RUCK, "shoes": ""}, EASTERN, {7, 8}).data.shoes_id is None
    assert parse_ruck_form(RUCK, EASTERN, {7, 8}).data.shoes_id is None


@pytest.mark.parametrize("typed", ["9", "abc", "-7", "7.0"])
def test_the_ruck_form_refuses_a_pair_that_is_not_in_the_list(typed):
    form = parse_ruck_form({**RUCK, "shoes": typed}, EASTERN, {7, 8})

    assert not form.ok
    assert form.errors == {"shoes": "Pick a pair from the list."}


# ---------- The gear form ----------


def test_good_gear_form():
    form = parse_gear_form(SHOES)

    assert form.ok
    assert form.data.kind == KIND_SHOES
    assert form.data.name == "Trail shoes"
    assert form.data.note == "Wide and flat."
    assert form.data.started_on == date(2027, 1, 1)
    assert form.data.retired_on is None
    assert form.data.weight_lb is None
    assert form.data.start_miles == 120.0
    assert form.data.life_miles == 500.0
    assert form.data.worn_now is True
    assert form.data.mark_rucks is False


def test_gear_form_needs_only_a_kind_and_a_name():
    form = parse_gear_form({"kind": "other", "name": "Headlamp"})

    assert form.ok
    assert form.data.started_on is None
    assert form.data.start_miles == 0.0
    assert form.data.life_miles is None
    assert form.data.worn_now is False


def test_only_shoes_keep_the_values_for_shoes():
    form = parse_gear_form({**SHOES, "kind": "pack", "weight_lb": "4.5", "mark_rucks": "1"})

    assert form.ok
    assert form.data.weight_lb == 4.5
    assert form.data.start_miles == 0.0
    assert form.data.life_miles is None
    assert form.data.worn_now is False
    assert form.data.mark_rucks is False


def test_a_retired_pair_is_not_the_pair_worn_now():
    form = parse_gear_form({**SHOES, "retired_on": "2027-03-01"})

    assert form.ok
    assert form.data.retired_on == date(2027, 3, 1)
    assert form.data.worn_now is False


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"name": ""}, "name"),
        ({"name": "x" * 121}, "name"),
        ({"note": "x" * 501}, "note"),
        ({"kind": "hat"}, "kind"),
        ({"kind": ""}, "kind"),
        ({"started_on": "January"}, "started_on"),
        ({"retired_on": "2026-12-31"}, "retired_on"),
        ({"weight_lb": "heavy"}, "weight_lb"),
        ({"weight_lb": "-1"}, "weight_lb"),
        ({"start_miles": "-5"}, "start_miles"),
        ({"life_miles": "0"}, "life_miles"),
        ({"life_miles": "many"}, "life_miles"),
        ({"started_on": "", "mark_rucks": "1"}, "started_on"),
    ],
)
def test_gear_form_marks_a_wrong_value(changes, field):
    form = parse_gear_form({**SHOES, **changes})

    assert not form.ok
    assert list(form.errors) == [field]


def test_blank_gear_form_starts_a_pair_today():
    form = blank_gear_form(date(2027, 2, 3))

    assert form.values["kind"] == KIND_SHOES
    assert form.values["started_on"] == "2027-02-03"
    assert form.values["name"] == ""


def test_gear_form_shows_a_saved_item():
    item = Gear(
        kind=KIND_SHOES,
        name="Trail shoes",
        started_on=date(2027, 1, 1),
        start_miles=120.0,
        life_miles=500.0,
        weight_lb=1.5,
        worn_now=True,
    )

    values = gear_form_for(item).values

    assert values["started_on"] == "2027-01-01"
    assert values["retired_on"] == ""
    assert values["start_miles"] == "120"
    assert values["life_miles"] == "500"
    assert values["weight_lb"] == "1.5"
    assert values["worn_now"] == "1"
    # The form never comes back with this box ticked.
    assert values["mark_rucks"] == ""
    assert parse_gear_form(values).ok


# ---------- The desk ----------


def test_the_desk_links_to_the_gear(make_app, client_for):
    assert '<a href="/admin/gear">Gear</a>' in client_for(make_app()).get("/admin").text


def test_the_gear_list_starts_empty(make_app, client_for):
    page = client_for(make_app()).get("/admin/gear").text

    assert "No gear yet." in page
    assert 'href="/admin/gear/new"' in page


def test_new_gear_form_starts_on_today(make_app, client_for):
    page = client_for(make_app(today=date(2027, 2, 3))).get("/admin/gear/new").text

    assert "Add gear" in page
    assert 'name="started_on" type="date" value="2027-02-03"' in page
    assert '<option value="shoes" selected>Shoes</option>' in page


def test_save_gear(make_app, client_for, all_gear):
    app = make_app()

    response = client_for(app).post("/admin/gear/new", data=SHOES)

    (item,) = all_gear(app)
    assert response.status_code == 303
    assert response.headers["location"] == "/admin/gear"
    assert item.kind == KIND_SHOES
    assert item.name == "Trail shoes"
    assert item.started_on == date(2027, 1, 1)
    assert item.start_miles == 120.0
    assert item.life_miles == 500.0
    assert item.worn_now is True


def test_a_wrong_gear_form_comes_back_with_the_text(make_app, client_for, all_gear):
    app = make_app()

    response = client_for(app).post("/admin/gear/new", data={**SHOES, "name": "", "life_miles": "lots"})

    assert response.status_code == 422
    assert "Give the item a name." in response.text
    assert 'value="lots"' in response.text
    assert 'name="worn_now" value="1" checked' in response.text
    assert all_gear(app) == []


def test_the_gear_list_shows_each_item_with_its_miles(make_app, client_for, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(app, "Trail shoes", start_miles=100.0, worn_now=True)
    add_gear(app, "Old shoes", retired_on=date(2027, 1, 1))
    add_gear(app, "The pack", kind=KIND_PACK)
    add_ruck(app, date(2027, 1, 5), 4.5, shoes_id=pair_id)

    page = client_for(app).get("/admin/gear").text

    assert "Trail shoes" in page
    assert "104.5 mi" in page
    assert "worn now" in page
    assert "retired" in page
    assert f'href="/admin/gear/{pair_id}/edit"' in page
    assert page.index("Trail shoes") < page.index("The pack") < page.index("Old shoes")


def test_only_one_pair_is_worn_now(make_app, client_for, add_gear, all_gear):
    app = make_app()
    add_gear(app, "First pair", worn_now=True)

    client_for(app).post("/admin/gear/new", data={**SHOES, "name": "Second pair"})

    first, second = all_gear(app)
    assert first.worn_now is False
    assert second.worn_now is True


def test_a_pair_that_is_not_worn_now_leaves_the_mark_alone(make_app, client_for, add_gear, all_gear):
    app = make_app()
    add_gear(app, "First pair", worn_now=True)

    client_for(app).post("/admin/gear/new", data={**SHOES, "name": "Second pair", "worn_now": ""})

    first, second = all_gear(app)
    assert first.worn_now is True
    assert second.worn_now is False


def test_a_new_pair_can_take_the_rucks_that_have_none(make_app, client_for, add_gear, add_ruck, all_gear, all_rucks):
    app = make_app()
    other = add_gear(app, "Other pair")
    add_ruck(app, date(2026, 12, 31), 3.0)
    add_ruck(app, date(2027, 1, 1), 3.0)
    add_ruck(app, date(2027, 1, 2), 3.0, shoes_id=other)
    add_ruck(app, date(2027, 1, 3), 3.0)
    client = client_for(app)

    response = client.post("/admin/gear/new", data={**SHOES, "mark_rucks": "1"})

    assert response.headers["location"] == "/admin/gear?marked=2"
    new = all_gear(app)[-1].id
    assert [ruck.shoes_id for ruck in all_rucks(app)] == [None, new, other, new]
    assert "The pair is now on 2 more rucks." in client.get("/admin/gear?marked=2").text


def test_a_retired_pair_takes_rucks_up_to_its_last_day(make_app, client_for, add_ruck, all_rucks):
    app = make_app()
    add_ruck(app, date(2027, 1, 1), 3.0)
    add_ruck(app, date(2027, 1, 20), 3.0)

    client_for(app).post("/admin/gear/new", data={**SHOES, "retired_on": "2027-01-10", "mark_rucks": "1"})

    assert [ruck.shoes_id for ruck in all_rucks(app)] == [1, None]


def test_gear_leaves_the_rucks_alone_with_the_box_empty(make_app, client_for, add_ruck, all_rucks):
    app = make_app()
    add_ruck(app, date(2027, 1, 1), 3.0)

    response = client_for(app).post("/admin/gear/new", data=SHOES)

    assert response.headers["location"] == "/admin/gear"
    assert [ruck.shoes_id for ruck in all_rucks(app)] == [None]


def test_edit_gear(make_app, client_for, add_gear, all_gear):
    app = make_app()
    item_id = add_gear(app, "Trail shoes", start_miles=10.0)
    client = client_for(app)

    page = client.get(f"/admin/gear/{item_id}/edit").text
    response = client.post(
        f"/admin/gear/{item_id}/edit", data={**SHOES, "name": "Trail shoes, first pair", "retired_on": "2027-02-01"}
    )

    (item,) = all_gear(app)
    assert "Edit gear" in page
    assert 'name="name" type="text" value="Trail shoes"' in page
    assert response.status_code == 303
    assert item.name == "Trail shoes, first pair"
    assert item.retired_on == date(2027, 2, 1)
    assert item.worn_now is False


def test_a_wrong_edit_changes_nothing(make_app, client_for, add_gear, all_gear):
    app = make_app()
    item_id = add_gear(app, "Trail shoes")

    response = client_for(app).post(f"/admin/gear/{item_id}/edit", data={**SHOES, "name": ""})

    assert response.status_code == 422
    assert all_gear(app)[0].name == "Trail shoes"


def test_delete_gear_keeps_the_rucks(make_app, client_for, add_gear, add_ruck, all_gear, all_rucks):
    app = make_app()
    gone = add_gear(app, "Trail shoes")
    kept = add_gear(app, "Road shoes")
    add_ruck(app, date(2027, 1, 1), 3.0, shoes_id=gone)
    add_ruck(app, date(2027, 1, 2), 3.0, shoes_id=kept)

    response = client_for(app).post(f"/admin/gear/{gone}/delete")

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/gear"
    assert [item.id for item in all_gear(app)] == [kept]
    assert [ruck.shoes_id for ruck in all_rucks(app)] == [None, kept]


@pytest.mark.parametrize("address", ["/admin/gear/9/edit", "/admin/gear/9/delete"])
def test_gear_that_is_not_there(make_app, client_for, address):
    client = client_for(make_app())

    assert client.post(address, data=SHOES).status_code == 404
    assert client.get("/admin/gear/9/edit").status_code == 404


def test_saving_gear_copies_the_database(make_app, client_for, settings):
    app = make_app()

    client_for(app).post("/admin/gear/new", data=SHOES)

    copies = [path.name for path in Path(settings.backup_dir).glob("ruck-*.db")]
    assert copies == ["ruck-2027-03-01.db"]


@pytest.mark.parametrize("address", GEAR_ADDRESSES)
def test_gear_pages_are_locked_until_sign_in_exists(locked_app, client_for, address):
    response = client_for(locked_app).get(address)

    assert response.status_code == 403
    assert "This gate is locked" in response.text


def test_locked_app_saves_no_gear(locked_app, client_for, add_gear, all_gear):
    item_id = add_gear(locked_app, "Trail shoes")
    client = client_for(locked_app)

    assert client.post("/admin/gear/new", data=SHOES).status_code == 403
    assert client.post(f"/admin/gear/{item_id}/edit", data=SHOES).status_code == 403
    assert client.post(f"/admin/gear/{item_id}/delete").status_code == 403
    assert [item.name for item in all_gear(locked_app)] == ["Trail shoes"]


def test_a_gear_form_from_another_site_is_refused(make_app, client_for, all_gear):
    app = make_app()

    response = client_for(app).post("/admin/gear/new", data=SHOES, headers={"origin": "https://evil.example"})

    assert response.status_code == 403
    assert all_gear(app) == []


# ---------- The pair on the ruck form ----------


def test_the_ruck_form_has_no_shoes_field_with_no_pair(make_app, client_for, add_gear):
    app = make_app()
    add_gear(app, "The pack", kind=KIND_PACK)

    assert 'name="shoes"' not in client_for(app).get("/admin/rucks/new").text


def test_a_new_ruck_form_offers_the_pair_worn_now(make_app, client_for, add_gear):
    app = make_app()
    spare = add_gear(app, "Spare pair")
    worn = add_gear(app, "Worn pair", worn_now=True)
    add_gear(app, "Old pair", retired_on=date(2027, 1, 1))

    page = client_for(app).get("/admin/rucks/new").text

    assert f'<option value="{worn}" selected>Worn pair</option>' in page
    assert f'<option value="{spare}">Spare pair</option>' in page
    assert '<option value="">No pair</option>' in page
    assert "Old pair" not in page


def test_save_a_ruck_with_a_pair(make_app, client_for, add_gear, all_rucks):
    app = make_app()
    pair_id = add_gear(app)

    response = client_for(app).post("/admin/rucks/new", data={**RUCK, "shoes": str(pair_id)})

    assert response.status_code == 303
    assert all_rucks(app)[0].shoes_id == pair_id


def test_a_ruck_form_refuses_a_pair_that_is_not_there(make_app, client_for, add_gear, all_rucks):
    app = make_app()
    add_gear(app)

    response = client_for(app).post("/admin/rucks/new", data={**RUCK, "shoes": "99"})

    assert response.status_code == 422
    assert "Pick a pair from the list." in response.text
    assert all_rucks(app) == []


def test_an_old_ruck_keeps_its_retired_pair_in_the_list(make_app, client_for, add_gear, add_ruck, all_rucks):
    app = make_app()
    retired = add_gear(app, "Old pair", retired_on=date(2027, 1, 31))
    ruck_id = add_ruck(app, date(2027, 1, 5), 4.0, shoes_id=retired)
    client = client_for(app)

    page = client.get(f"/admin/rucks/{ruck_id}/edit").text
    response = client.post(f"/admin/rucks/{ruck_id}/edit", data={**RUCK, "shoes": str(retired)})

    assert f'<option value="{retired}" selected>Old pair (retired)</option>' in page
    assert response.status_code == 303
    assert all_rucks(app)[0].shoes_id == retired


def test_an_edit_can_take_the_pair_off_a_ruck(make_app, client_for, add_gear, add_ruck, all_rucks):
    app = make_app()
    pair_id = add_gear(app)
    ruck_id = add_ruck(app, date(2027, 1, 5), 4.0, shoes_id=pair_id)

    client_for(app).post(f"/admin/rucks/{ruck_id}/edit", data={**RUCK, "shoes": ""})

    assert all_rucks(app)[0].shoes_id is None


# ---------- The import ----------


def test_a_hike_from_the_import_gets_the_pair_worn_now(make_app, client_for, add_gear, all_rucks):
    app = make_app(ingest_token=TOKEN)
    add_gear(app, "Spare pair")
    worn = add_gear(app, "Worn pair", worn_now=True)

    response = client_for(app).post("/ingest/apple-health", json=payload(WORKOUT), headers=GOOD_HEADERS)

    assert response.status_code == 200
    assert [ruck.shoes_id for ruck in all_rucks(app)] == [worn]


def test_a_hike_from_the_import_has_no_pair_when_none_is_worn(make_app, client_for, add_gear, all_rucks):
    app = make_app(ingest_token=TOKEN)
    add_gear(app, "Spare pair")

    client_for(app).post("/ingest/apple-health", json=payload(WORKOUT), headers=GOOD_HEADERS)

    assert [ruck.shoes_id for ruck in all_rucks(app)] == [None]


# ---------- The gear page ----------


def test_each_page_links_to_the_gear(make_app, client_for):
    client = client_for(make_app())

    assert '<a href="/gear">The gear</a>' in client.get("/").text
    assert '<a href="/gear" aria-current="page">The gear</a>' in client.get("/gear").text


def test_the_gear_page_with_no_gear(make_app, client_for):
    response = client_for(make_app()).get("/gear")

    assert response.status_code == 200
    assert "No gear listed yet." in response.text
    assert "<svg" not in response.text


def test_the_gear_page_shows_the_shoes_the_pack_and_the_rest(make_app, client_for, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(
        app,
        "Trail shoes",
        note="Wide and flat.",
        started_on=date(2027, 1, 1),
        start_miles=100.0,
        life_miles=500.0,
        worn_now=True,
    )
    add_gear(app, "Old shoes", started_on=date(2026, 5, 1), retired_on=date(2026, 12, 31), start_miles=480.0)
    add_gear(app, "The pack", kind=KIND_PACK, weight_lb=4.5, note="No frame.")
    add_gear(app, "Headlamp", kind=KIND_OTHER)
    heavy = add_ruck(app, date(2027, 1, 5), 25.0, shoes_id=pair_id, pack_weight_lb=45.0)
    add_ruck(app, date(2027, 1, 6), 25.0, shoes_id=pair_id, pack_weight_lb=35.0)

    page = client_for(app).get("/gear").text

    # The pair in use: 100 miles before the log and 50 in it.
    assert f'id="gear-{pair_id}"' in page
    assert '<span class="value">150.0</span>' in page
    assert "350 miles left of 500" in page
    assert 'class="meter-fill" width="30.00%"' in page
    assert "worn now" in page
    assert "2 rucks · since Jan 1, 2027 · last out Jan 6" in page
    assert "Wide and flat." in page
    # The pack.
    assert '<span class="value">35</span>' in page
    assert f'<a href="/rucks/{heavy}">Jan 5, 2027</a>' in page
    assert '<span class="value">1.0</span> <span class="unit">ton-miles</span>' in page
    assert '<span class="num">4.5</span> lb' in page
    assert "No frame." in page
    assert "Headlamp" in page
    # The retired pair has its miles, and no meter.
    assert "Retired" in page
    assert '<span class="value">480.0</span>' in page
    assert "0 rucks · May 1, 2026 to Dec 31, 2026" in page
    assert page.count('class="meter"') == 1
    # The page obeys the content rules of the site.
    assert "style=" not in page
    assert "<script" not in page


def test_the_gear_page_says_when_a_pair_is_past_its_life(make_app, client_for, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(app, start_miles=495.0, life_miles=500.0)
    add_ruck(app, date(2027, 1, 5), 25.0, shoes_id=pair_id)

    page = client_for(app).get("/gear").text

    assert "20 miles past its 500" in page
    assert 'class="meter-fill meter-over" width="100.00%"' in page


def test_the_gear_page_with_pack_weights_and_no_gear(make_app, client_for, add_ruck):
    app = make_app()
    add_ruck(app, date(2027, 1, 5), 4.0, pack_weight_lb=45.0)

    page = client_for(app).get("/gear").text

    assert "No pair is listed as in use." in page
    assert '<span class="value">45</span>' in page
    assert "Retired" not in page


def test_the_gear_page_is_public_when_the_desk_is_locked(locked_app, client_for, add_gear):
    add_gear(locked_app, "Trail shoes")

    response = client_for(locked_app).get("/gear")

    assert response.status_code == 200
    assert "Trail shoes" in response.text


def test_a_ruck_page_names_its_shoes(make_app, client_for, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(app, "Trail shoes")
    with_pair = add_ruck(app, date(2027, 1, 5), 4.0, shoes_id=pair_id)
    bare = add_ruck(app, date(2027, 1, 6), 4.0)
    client = client_for(app)

    assert f'Shoes: <a href="/gear#gear-{pair_id}">Trail shoes</a>' in client.get(f"/rucks/{with_pair}").text
    assert "Shoes:" not in client.get(f"/rucks/{bare}").text


def test_a_ruck_page_still_opens_after_its_pair_is_deleted(make_app, client_for, add_gear, add_ruck):
    app = make_app()
    pair_id = add_gear(app, "Trail shoes")
    ruck_id = add_ruck(app, date(2027, 1, 5), 4.0, shoes_id=pair_id)
    client = client_for(app)

    client.post(f"/admin/gear/{pair_id}/delete")
    response = client.get(f"/rucks/{ruck_id}")

    assert response.status_code == 200
    assert "Shoes:" not in response.text


# ---------- The demo ----------


def test_the_demo_has_gear_and_each_ruck_has_a_pair(make_app, all_gear, all_rucks):
    app = make_app()
    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 6, 15), EASTERN)

    shelf = shelf_of(app)
    (worn,) = shelf.pairs
    (retired,) = shelf.retired_pairs
    assert worn.gear.worn_now
    assert retired.gear.retired_on == date(2027, 3, 19)
    assert len(shelf.items) == 3
    assert {ruck.shoes_id for ruck in all_rucks(app)} == {worn.gear.id, retired.gear.id}
    assert all(
        ruck.shoes_id == (worn.gear.id if ruck.local_date >= date(2027, 3, 20) else retired.gear.id)
        for ruck in all_rucks(app)
    )


def test_the_demo_has_one_pair_early_in_the_year(make_app, all_gear):
    app = make_app()
    with app.state.open_session() as session:
        seed(session, 2027, date(2027, 2, 1), EASTERN)

    shelf = shelf_of(app)
    assert [pair.gear.worn_now for pair in shelf.pairs] == [True]
    assert shelf.retired_pairs == []


def test_the_demo_adds_no_gear_before_the_year(make_app, all_gear):
    app = make_app()
    with app.state.open_session() as session:
        seed(session, 2027, date(2026, 12, 28), EASTERN)

    assert all_gear(app) == []
