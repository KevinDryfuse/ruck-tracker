from datetime import date, time


def test_trailhead_lists_recent_rucks(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 5))
    add_ruck(app, date(2027, 1, 2), 4.0, title="Night loop", pack_weight_lb=35.0, duration_s=4080)
    add_ruck(app, date(2027, 1, 4), 6.5, log_entry="Cold and clear.")

    page = client_for(app).get("/").text

    assert "Night loop" in page
    assert "35 lb pack · 1 h 08 min" in page
    assert "Cold and clear." in page
    assert "Read the whole log" in page
    # The newest ruck is first.
    assert page.index("Mon, Jan 4") < page.index("Sat, Jan 2")


def test_log_groups_rucks_by_month(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 2, 10))
    add_ruck(app, date(2027, 1, 10), 4.0)
    add_ruck(app, date(2027, 1, 20), 5.5)
    add_ruck(app, date(2027, 2, 3), 6.0)

    page = client_for(app).get("/rucks").text

    assert "The 2027 log" in page
    assert page.index("February 2027") < page.index("January 2027")
    assert '<span class="num">3</span> rucks' in page
    assert '<span class="num">15.5</span> miles' in page
    assert '<span class="num">9.5</span> mi' in page


def test_log_opens_on_the_newest_year_and_links_the_others(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 5))
    add_ruck(app, date(2026, 12, 30), 3.0, title="Old year ruck")
    add_ruck(app, date(2027, 1, 2), 4.0, title="New year ruck")
    client = client_for(app)

    newest = client.get("/rucks").text
    older = client.get("/rucks?year=2026").text

    assert "New year ruck" in newest
    assert "Old year ruck" not in newest
    assert 'href="/rucks?year=2026"' in newest
    assert "Old year ruck" in older


def test_empty_log(make_app, client_for):
    page = client_for(make_app()).get("/rucks").text

    assert "No pages yet." in page


def test_ruck_page_shows_the_numbers(make_app, client_for, add_ruck):
    app = make_app()
    ruck_id = add_ruck(
        app,
        date(2027, 1, 1),
        4.0,
        title="Night loop",
        duration_s=68 * 60,
        elevation_gain_m=125.0,
        pack_weight_lb=37.5,
        log_entry="First line.\n\nSecond paragraph.",
    )

    page = client_for(app).get(f"/rucks/{ruck_id}").text

    assert "Night loop" in page
    assert "Friday, January 1, 2027" in page
    assert '<span class="value">4.00</span>' in page
    assert '<span class="value">37.5</span>' in page
    assert '<span class="value">1:08</span>' in page
    assert '<span class="value">17:00</span>' in page
    assert '<span class="value">410</span>' in page
    assert "<p>First line.</p>" in page
    assert "<p>Second paragraph.</p>" in page


def test_ruck_page_leaves_out_what_is_missing(make_app, client_for, add_ruck):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0)

    page = client_for(app).get(f"/rucks/{ruck_id}").text

    assert "<dt>Miles</dt>" in page
    for label in ("Pack", "Time", "Pace", "Climb"):
        assert f"<dt>{label}</dt>" not in page


def test_ruck_page_never_shows_the_start_time(make_app, client_for, add_ruck):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0, start=time(4, 37))

    page = client_for(app).get(f"/rucks/{ruck_id}").text

    assert "4:37" not in page
    assert "04:37" not in page


def test_ruck_page_numbers_and_links_its_neighbours(make_app, client_for, add_ruck):
    app = make_app()
    first = add_ruck(app, date(2027, 1, 1), 3.0)
    second = add_ruck(app, date(2027, 1, 2), 3.0)
    third = add_ruck(app, date(2027, 1, 3), 3.0)
    client = client_for(app)

    middle = client.get(f"/rucks/{second}").text
    last = client.get(f"/rucks/{third}").text

    assert "page 2 of 2027" in middle
    assert f'rel="prev" href="/rucks/{first}"' in middle
    assert f'rel="next" href="/rucks/{third}"' in middle
    assert "page 3 of 2027" in last
    assert 'rel="next"' not in last


def test_two_rucks_on_one_day_keep_their_order(make_app, client_for, add_ruck):
    app = make_app()
    morning = add_ruck(app, date(2027, 1, 1), 3.0, start=time(6, 0))
    night = add_ruck(app, date(2027, 1, 1), 3.0, start=time(22, 0))
    client = client_for(app)

    assert "page 1 of 2027" in client.get(f"/rucks/{morning}").text
    assert "page 2 of 2027" in client.get(f"/rucks/{night}").text


def test_log_entry_cannot_put_code_in_the_page(make_app, client_for, add_ruck):
    app = make_app()
    ruck_id = add_ruck(app, date(2027, 1, 1), 3.0, title="<b>bold</b>", log_entry="<script>alert(1)</script>")

    page = client_for(app).get(f"/rucks/{ruck_id}").text

    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;" in page
    assert "<b>bold</b>" not in page


def test_missing_ruck_gets_the_404_page(make_app, client_for):
    response = client_for(make_app()).get("/rucks/999")

    assert response.status_code == 404
    assert "Off the trail" in response.text
