from datetime import date


def test_health_check(make_app, client_for):
    response = client_for(make_app()).get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_page_shows_the_goal(make_app, client_for):
    response = client_for(make_app()).get("/")

    assert response.status_code == 200
    assert "of 1,500 miles" in response.text
    assert "Fifteen Hundred" in response.text


def test_page_counts_down_before_the_year(make_app, client_for):
    response = client_for(make_app(today=date(2026, 12, 28))).get("/")

    assert "the trail opens in 4 days" in response.text
    assert "Days to start" in response.text
    assert "an even pace" not in response.text


def test_page_says_tomorrow_on_the_last_day_before(make_app, client_for):
    response = client_for(make_app(today=date(2026, 12, 31))).get("/")

    assert "the trail opens tomorrow" in response.text


def test_total_counts_only_rucks_in_the_goal_year(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 1, 3))
    add_ruck(app, date(2026, 12, 31), 9.0)
    add_ruck(app, date(2027, 1, 1), 4.0)
    add_ruck(app, date(2027, 1, 2), 6.5)

    response = client_for(app).get("/")

    assert '<span class="hero-num">10.5</span>' in response.text
    assert "day 3 of 365" in response.text


def test_page_shows_ahead_and_behind(make_app, client_for, add_ruck):
    ahead = make_app(today=date(2027, 1, 2))
    add_ruck(ahead, date(2027, 1, 1), 10.0)
    assert "ahead of an even pace" in client_for(ahead).get("/").text


def test_page_shows_behind(make_app, client_for):
    response = client_for(make_app(today=date(2027, 2, 1))).get("/")

    assert "behind an even pace" in response.text


def test_page_shows_goal_reached(make_app, client_for, add_ruck):
    app = make_app(today=date(2027, 12, 1))
    add_ruck(app, date(2027, 11, 30), 1502.0)

    response = client_for(app).get("/")

    assert "goal reached" in response.text
    assert "Past the goal by" in response.text


def test_pages_send_security_headers(make_app, client_for):
    response = client_for(make_app()).get("/")

    assert "default-src 'self'" in response.headers["content-security-policy"]
    assert response.headers["x-content-type-options"] == "nosniff"


def test_stylesheet_is_served(make_app, client_for):
    response = client_for(make_app()).get("/static/css/site.css")

    assert response.status_code == 200
    assert "text/css" in response.headers["content-type"]


def test_api_docs_are_off(make_app, client_for):
    client = client_for(make_app())

    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


# ---------- A past year ----------


def test_recent_pages_leave_out_an_old_year(make_app, client_for, add_ruck):
    app = make_app(today=date(2026, 12, 29))
    old = add_ruck(app, date(2025, 12, 30), 5.0)
    new = add_ruck(app, date(2026, 12, 28), 3.0)

    text = client_for(app).get("/").text

    assert f'href="/rucks/{new}"' in text
    assert f'href="/rucks/{old}"' not in text


def test_recent_pages_are_empty_when_each_ruck_is_old(make_app, client_for, add_ruck):
    app = make_app(today=date(2026, 12, 29))
    add_ruck(app, date(2025, 12, 30), 5.0)

    text = client_for(app).get("/").text

    assert "No pages yet." in text


def test_a_past_goal_links_to_its_tally(make_app, client_for, add_ruck):
    app = make_app(today=date(2026, 12, 29), past_goals=((2025, 1500.0),))
    add_ruck(app, date(2025, 6, 1), 20.0)
    add_ruck(app, date(2025, 6, 2), 12.5)

    text = client_for(app).get("/").text

    assert '<a href="/tally?year=2025">2025: 32.5 of 1,500 miles</a>' in text


def test_a_past_goal_with_no_ruck_is_not_shown(make_app, client_for):
    app = make_app(today=date(2026, 12, 29), past_goals=((2025, 1500.0),))

    assert "/tally?year=2025" not in client_for(app).get("/").text
