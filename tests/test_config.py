import pytest

from app.config import (
    EDIT_AUTH_ACCESS,
    MIN_INGEST_TOKEN,
    Settings,
    load_settings,
    read_emails,
    read_instagram_handle,
    read_team_domain,
)


@pytest.mark.parametrize(
    "text",
    [
        "myteam",
        "myteam.cloudflareaccess.com",
        "https://myteam.cloudflareaccess.com",
        "  HTTPS://MyTeam.cloudflareaccess.com/  ",
    ],
)
def test_team_domain_is_tidied(text):
    assert read_team_domain(text) == "myteam.cloudflareaccess.com"


def test_empty_team_domain_stays_empty():
    assert read_team_domain("  ") == ""


@pytest.mark.parametrize(
    "text",
    [
        "evil.example.com",
        "myteam.cloudflareaccess.com.evil.example",
        "evil.example/myteam.cloudflareaccess.com",
        "evil.example#.cloudflareaccess.com",
        "a.b.cloudflareaccess.com",
        ".cloudflareaccess.com",
    ],
)
def test_team_domain_must_be_a_cloudflare_access_address(text):
    # The app gets its keys from this address. A different address could publish its own keys.
    with pytest.raises(ValueError, match="ACCESS_TEAM_DOMAIN"):
        read_team_domain(text)


def test_emails_are_split_and_made_small():
    assert read_emails(" Me@Example.com , you@example.com,, ") == frozenset({"me@example.com", "you@example.com"})
    assert read_emails("") == frozenset()


def test_new_settings_lock_the_desk_and_name_what_is_missing():
    settings = Settings()

    assert settings.edit_auth == EDIT_AUTH_ACCESS
    assert settings.access_missing == ["ACCESS_TEAM_DOMAIN", "ACCESS_AUD", "ACCESS_EMAILS"]


def test_sign_in_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("ACCESS_TEAM_DOMAIN", "myteam")
    monkeypatch.setenv("ACCESS_AUD", "  abc123  ")
    monkeypatch.setenv("ACCESS_EMAILS", "Me@Example.com")

    settings = load_settings()

    assert settings.access_missing == []
    assert settings.access_aud == "abc123"
    assert settings.access_emails == frozenset({"me@example.com"})
    assert settings.access_issuer == "https://myteam.cloudflareaccess.com"
    assert settings.access_certs_url == "https://myteam.cloudflareaccess.com/cdn-cgi/access/certs"


def test_bad_edit_auth_stops_the_app(monkeypatch):
    monkeypatch.setenv("EDIT_AUTH", "open")

    with pytest.raises(ValueError, match="EDIT_AUTH"):
        load_settings()


def test_new_settings_keep_the_import_off():
    assert not Settings().ingest_ready


def test_the_import_needs_a_long_token():
    assert not Settings(ingest_token="x" * (MIN_INGEST_TOKEN - 1)).ingest_ready
    assert Settings(ingest_token="x" * MIN_INGEST_TOKEN).ingest_ready


def test_the_token_stays_out_of_the_text_form_of_the_settings():
    assert "hide-me" not in repr(Settings(ingest_token="hide-me"))


def test_import_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("INGEST_TOKEN", "  " + "x" * 40 + "  ")
    monkeypatch.setenv("RUCK_WORKOUT_TYPES", "Hiking, Walk")

    settings = load_settings()

    assert settings.ingest_token == "x" * 40
    assert settings.ruck_workout_types == frozenset({"hiking", "walk"})


def test_hiking_is_the_ruck_type_when_none_is_set(monkeypatch):
    monkeypatch.setenv("RUCK_WORKOUT_TYPES", " ")

    assert load_settings().ruck_workout_types == frozenset({"hiking"})


def test_a_ruck_from_the_import_weighs_45_pounds_by_default():
    assert Settings().assumed_pack_lb == 45
    assert Settings(default_pack_lb=0).assumed_pack_lb is None


def test_the_pack_weight_and_terrain_folder_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("DEFAULT_PACK_LB", " 40 ")
    monkeypatch.setenv("TERRAIN_DIR", " /srv/terrain ")

    settings = load_settings()

    assert settings.default_pack_lb == 40
    assert settings.terrain_dir == "/srv/terrain"


def test_empty_pack_weight_and_terrain_settings_use_the_defaults(monkeypatch):
    monkeypatch.setenv("DEFAULT_PACK_LB", "")
    monkeypatch.setenv("TERRAIN_DIR", "")

    settings = load_settings()

    assert settings.default_pack_lb == 45
    assert settings.terrain_dir == "terrain"


def test_a_negative_pack_weight_stops_the_app(monkeypatch):
    monkeypatch.setenv("DEFAULT_PACK_LB", "-5")

    with pytest.raises(ValueError, match="DEFAULT_PACK_LB"):
        load_settings()


@pytest.mark.parametrize(
    "text",
    [
        "example.handle_1",
        "@example.handle_1",
        "  Example.Handle_1  ",
        "https://www.instagram.com/example.handle_1/",
        "https://instagram.com/example.handle_1",
        "instagram.com/example.handle_1?igsh=abc123",
        "https://www.instagram.com/example.handle_1/?hl=en#top",
    ],
)
def test_instagram_handle_is_tidied(text):
    assert read_instagram_handle(text) == "example.handle_1"


def test_empty_instagram_handle_stays_empty():
    assert read_instagram_handle("  ") == ""


@pytest.mark.parametrize(
    "text",
    [
        "two words",
        "x" * 31,
        "https://www.instagram.com/",
        "https://www.instagram.com/p/Cabc123/",
        "https://www.instagram.com/reel/Cabc123/",
        "https://evil.example/instagram.com/name",
        "https://instagram.com.evil.example/name",
        "javascript:alert(1)",
        'name"onclick="x',
    ],
)
def test_instagram_handle_must_be_a_handle(text):
    # The footer puts the handle in a link. A different address must not get in.
    with pytest.raises(ValueError, match="INSTAGRAM_HANDLE"):
        read_instagram_handle(text)


def test_new_settings_have_no_instagram_address():
    assert Settings().instagram_url == ""


def test_the_instagram_address_comes_from_the_handle():
    settings = Settings(instagram_handle="example.handle_1")

    assert settings.instagram_url == "https://www.instagram.com/example.handle_1/"


def test_instagram_settings_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_HANDLE", " @Example.Handle_1 ")
    monkeypatch.setenv("INSTAGRAM_NAME", "  night miles  ")

    settings = load_settings()

    assert settings.instagram_handle == "example.handle_1"
    assert settings.instagram_name == "night miles"


def test_the_instagram_link_keeps_its_words_when_none_are_set(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_NAME", " ")

    assert load_settings().instagram_name == "a midnight hike"


def test_the_maps_show_the_whole_route_unless_the_setting_is_on(monkeypatch):
    assert load_settings().hide_route_ends is False

    monkeypatch.setenv("HIDE_ROUTE_ENDS", " 1 ")
    assert load_settings().hide_route_ends is True

    monkeypatch.setenv("HIDE_ROUTE_ENDS", "0")
    assert load_settings().hide_route_ends is False


def test_the_app_has_no_tile_server_until_one_is_set(monkeypatch):
    settings = load_settings()

    assert settings.map_tile_url == ""
    assert settings.map_credit == "© OpenStreetMap contributors"
    assert settings.map_credit_url == ""


def test_osm_means_the_tiles_of_openstreetmap(monkeypatch):
    monkeypatch.setenv("MAP_TILE_URL", " OSM ")

    settings = load_settings()

    assert settings.map_tile_url == "https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    assert settings.map_credit_url == "https://www.openstreetmap.org/copyright"


def test_a_different_tile_server_has_its_own_credit_and_no_link(monkeypatch):
    monkeypatch.setenv("MAP_TILE_URL", "https://tiles.example/{z}/{x}/{y}.png")
    monkeypatch.setenv("MAP_CREDIT", " Example Maps ")
    monkeypatch.setenv("TILE_DIR", " /srv/tiles ")

    settings = load_settings()

    assert settings.map_tile_url == "https://tiles.example/{z}/{x}/{y}.png"
    assert settings.map_credit == "Example Maps"
    assert settings.map_credit_url == ""
    assert settings.tile_dir == "/srv/tiles"


@pytest.mark.parametrize(
    "text",
    [
        "http://tiles.example/{z}/{x}/{y}.png",
        "https://tiles.example/{z}/{x}.png",
        "https://tiles.example/{z}/{x}/{y}/{style}.png",
        "tiles.example",
    ],
)
def test_a_bad_tile_address_stops_the_app(monkeypatch, text):
    monkeypatch.setenv("MAP_TILE_URL", text)

    with pytest.raises(ValueError, match="MAP_TILE_URL"):
        load_settings()


def test_a_bad_instagram_handle_stops_the_app(monkeypatch):
    monkeypatch.setenv("INSTAGRAM_HANDLE", "two words")

    with pytest.raises(ValueError, match="INSTAGRAM_HANDLE"):
        load_settings()


# ---------- The pull of a past year ----------


def test_new_settings_have_no_strava_keys_and_no_past_goal():
    settings = Settings()

    assert settings.strava_ready is False
    assert settings.past_goals == ()
    assert settings.goal_for(2027) == 1500.0
    assert settings.goal_for(2025) is None


def test_strava_keys_and_past_goals_come_from_the_environment(monkeypatch):
    monkeypatch.setenv("STRAVA_CLIENT_ID", " 123 ")
    monkeypatch.setenv("STRAVA_CLIENT_SECRET", "secret-value")
    monkeypatch.setenv("STRAVA_REFRESH_TOKEN", "refresh-value")
    monkeypatch.setenv("PAST_GOALS", "2025=1500, 2024=1000.5")

    settings = load_settings()

    assert settings.strava_ready is True
    assert settings.strava_client_id == "123"
    assert settings.past_goals == ((2024, 1000.5), (2025, 1500.0))
    assert settings.goal_for(2025) == 1500.0
    assert settings.goal_for(2026) is None


def test_strava_secrets_stay_out_of_the_text_of_the_settings(monkeypatch):
    monkeypatch.setenv("STRAVA_CLIENT_SECRET", "secret-value")
    monkeypatch.setenv("STRAVA_REFRESH_TOKEN", "refresh-value")

    text = repr(load_settings())

    assert "secret-value" not in text
    assert "refresh-value" not in text


@pytest.mark.parametrize("text", ["2025", "2025=", "year=1500", "2025=0", "2025=-5", "25=1500", "2025=1500;2024=1"])
def test_a_bad_past_goal_stops_the_app(monkeypatch, text):
    monkeypatch.setenv("PAST_GOALS", text)

    with pytest.raises(ValueError, match="PAST_GOALS"):
        load_settings()
