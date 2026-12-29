"""Settings for the app. Each value comes from an environment variable."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from zoneinfo import ZoneInfo

from app.tiles import OSM_CREDIT, OSM_CREDIT_URL, OSM_TILE_URL

# The edit pages ask Cloudflare Access who the visitor is.
EDIT_AUTH_ACCESS = "access"
# The edit pages trust the PC. Use this only while the port is closed to the network.
EDIT_AUTH_LOCAL = "local"

# Each Cloudflare Access team has an address that ends like this.
ACCESS_DOMAIN_END = ".cloudflareaccess.com"

# The import refuses a token shorter than this. A short token is easy to guess.
MIN_INGEST_TOKEN = 24

# An Instagram handle has 1 to 30 letters, digits, periods and underscores.
INSTAGRAM_HANDLE = re.compile(r"[a-z0-9._]{1,30}")
# These words start other Instagram addresses, like a post. They are not handles.
NOT_HANDLES = frozenset({"accounts", "explore", "p", "reel", "reels", "stories", "tv"})


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./data/ruck.db"
    timezone: str = "America/New_York"
    goal_year: int = 2027
    goal_miles: float = 1500.0
    site_title: str = "Fifteen Hundred"
    site_tagline: str = "a ruck journal"
    # The Instagram page of the rucks. The footer links to it. Empty means no link.
    instagram_handle: str = ""
    # The words of the link to the Instagram page.
    instagram_name: str = "a midnight hike"
    edit_auth: str = EDIT_AUTH_ACCESS
    # The Cloudflare Access team, like "myteam.cloudflareaccess.com".
    access_team_domain: str = ""
    # The AUD tag of the Access application that guards /admin.
    access_aud: str = ""
    # The emails that may edit, in small letters.
    access_emails: frozenset[str] = frozenset()
    # The token the phone sends with each import. Keep it out of logs and error text.
    ingest_token: str = field(default="", repr=False)
    # A workout is a ruck when its name has one of these words, in small letters.
    ruck_workout_types: frozenset[str] = frozenset({"hiking"})
    # The pack weight of a ruck from the import, in pounds. 0 leaves it empty.
    default_pack_lb: float = 45.0
    # The folder with the terrain files. The import works out the climb from them.
    terrain_dir: str = "terrain"
    # Leave the ground near each start and each end of a route off its map.
    hide_route_ends: bool = False
    # The address of the map tiles under a route, with {z}, {x} and {y}. Empty means contour lines and no real map.
    map_tile_url: str = ""
    # Who made the map tiles. The page shows it under each real map.
    map_credit: str = OSM_CREDIT
    # The folder for the map tiles and for the map pictures made from them.
    tile_dir: str = "tiles"
    # The folder for the copies of the database.
    backup_dir: str = "backups"
    # The folder for the photos of the rucks.
    photo_dir: str = "photos"
    # The keys of a Strava API application. Only the pull of a past year uses them.
    strava_client_id: str = ""
    strava_client_secret: str = field(default="", repr=False)
    strava_refresh_token: str = field(default="", repr=False)
    # The goal of each past year: the year, then the miles.
    past_goals: tuple[tuple[int, float], ...] = ()
    # Pretend today is this date. For the demo and for screenshots.
    today_override: date | None = None
    # Show a "demo data" label on each page.
    demo: bool = False

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    @property
    def instagram_url(self) -> str:
        """The address of the Instagram page. Empty when no handle is set."""
        if not self.instagram_handle:
            return ""
        return f"https://www.instagram.com/{self.instagram_handle}/"

    @property
    def map_credit_url(self) -> str:
        """Where the credit under a real map links to. Empty for tiles that are not from OpenStreetMap."""
        return OSM_CREDIT_URL if self.map_tile_url == OSM_TILE_URL else ""

    @property
    def access_issuer(self) -> str:
        """Who signs the tokens. A good token names this address as its issuer."""
        return f"https://{self.access_team_domain}"

    @property
    def access_certs_url(self) -> str:
        """Where Cloudflare publishes the keys that check a token."""
        return f"{self.access_issuer}/cdn-cgi/access/certs"

    @property
    def access_missing(self) -> list[str]:
        """Name each sign-in setting that has no value."""
        values = {
            "ACCESS_TEAM_DOMAIN": self.access_team_domain,
            "ACCESS_AUD": self.access_aud,
            "ACCESS_EMAILS": self.access_emails,
        }
        return [name for name, value in values.items() if not value]

    @property
    def assumed_pack_lb(self) -> float | None:
        """The pack weight to assume for a ruck. None when the setting is 0."""
        return self.default_pack_lb if self.default_pack_lb > 0 else None

    @property
    def strava_ready(self) -> bool:
        """True when the pull of a past year has its three keys."""
        return bool(self.strava_client_id and self.strava_client_secret and self.strava_refresh_token)

    def goal_for(self, year: int) -> float | None:
        """The goal of a year, in miles. None for a year with no goal."""
        if year == self.goal_year:
            return self.goal_miles
        return dict(self.past_goals).get(year)

    @property
    def ingest_ready(self) -> bool:
        """True when the import has a token that is long enough."""
        return len(self.ingest_token) >= MIN_INGEST_TOKEN


def read_team_domain(text: str) -> str:
    """Tidy the team domain. Accept "myteam", "myteam.cloudflareaccess.com" or the full address."""
    domain = text.strip().lower()
    if not domain:
        return ""

    domain = domain.removeprefix("https://").removeprefix("http://").split("/")[0]
    if "." not in domain:
        domain += ACCESS_DOMAIN_END

    # The app gets its keys from this address. Accept only a Cloudflare Access address.
    team = domain.removesuffix(ACCESS_DOMAIN_END)
    if not domain.endswith(ACCESS_DOMAIN_END) or not re.fullmatch(r"[a-z0-9-]+", team):
        raise ValueError(f'ACCESS_TEAM_DOMAIN must look like "myteam{ACCESS_DOMAIN_END}", not "{text}"')
    return domain


def read_instagram_handle(text: str) -> str:
    """Tidy the Instagram handle. Accept "name", "@name" or the address of the page."""
    handle = text.strip().lower()
    if not handle:
        return ""

    handle = handle.removeprefix("https://").removeprefix("http://").removeprefix("www.")
    if handle.startswith("instagram.com/"):
        # Keep the first part of the path. Drop what a share link adds after it.
        handle = re.split(r"[/?#]", handle.removeprefix("instagram.com/"))[0]
    handle = handle.removeprefix("@")

    # The footer puts the handle in a link. Accept only what Instagram accepts.
    if not INSTAGRAM_HANDLE.fullmatch(handle) or handle in NOT_HANDLES:
        raise ValueError(f'INSTAGRAM_HANDLE must be a handle or the address of the page, not "{text}"')
    return handle


def read_tile_url(text: str) -> str:
    """Tidy the address of the map tiles. Accept "osm" for the tiles of OpenStreetMap."""
    url = text.strip()
    if not url:
        return ""
    if url.lower() == "osm":
        return OSM_TILE_URL

    problem = f'MAP_TILE_URL must be "osm" or an https address with {{z}}, {{x}} and {{y}}, not "{text}"'
    if not url.startswith("https://") or not all(part in url for part in ("{z}", "{x}", "{y}")):
        raise ValueError(problem)
    try:
        url.format(z=0, x=0, y=0)
    except (KeyError, IndexError, ValueError) as error:
        raise ValueError(problem) from error
    return url


def read_past_goals(text: str) -> tuple[tuple[int, float], ...]:
    """Read the goals of past years, like "2025=1500, 2024=1000". Oldest first."""
    problem = f'PAST_GOALS must look like "2025=1500", not "{text}"'
    goals: dict[int, float] = {}
    for item in text.split(","):
        if not item.strip():
            continue
        year, equals, miles = item.partition("=")
        try:
            goals[int(year)] = float(miles)
        except ValueError as error:
            raise ValueError(problem) from error
        if not equals or not 1900 <= int(year) <= 2200 or not 0 < goals[int(year)] < 100_000:
            raise ValueError(problem)
    return tuple(sorted(goals.items()))


def read_emails(text: str) -> frozenset[str]:
    """Read a list of emails with a comma between them."""
    return read_words(text)


def read_words(text: str) -> frozenset[str]:
    """Read a list with a comma between the items. Return the items in small letters."""
    return frozenset(word.strip().lower() for word in text.split(",") if word.strip())


def load_settings() -> Settings:
    """Read the settings from the environment. Use the defaults for missing values."""
    env = os.environ
    defaults = Settings()

    edit_auth = env.get("EDIT_AUTH", defaults.edit_auth).strip().lower()
    if edit_auth not in (EDIT_AUTH_ACCESS, EDIT_AUTH_LOCAL):
        raise ValueError(f'EDIT_AUTH must be "access" or "local", not "{edit_auth}"')

    today_text = env.get("RUCK_TODAY", "").strip()
    workout_types = read_words(env.get("RUCK_WORKOUT_TYPES", ""))

    default_pack_lb = float(env.get("DEFAULT_PACK_LB", "").strip() or defaults.default_pack_lb)
    if default_pack_lb < 0:
        raise ValueError(f"DEFAULT_PACK_LB must be 0 or more, not {default_pack_lb:g}")

    return Settings(
        database_url=env.get("DATABASE_URL", defaults.database_url),
        timezone=env.get("RUCK_TZ", defaults.timezone),
        goal_year=int(env.get("GOAL_YEAR", defaults.goal_year)),
        goal_miles=float(env.get("GOAL_MILES", defaults.goal_miles)),
        site_title=env.get("SITE_TITLE", defaults.site_title),
        site_tagline=env.get("SITE_TAGLINE", defaults.site_tagline),
        instagram_handle=read_instagram_handle(env.get("INSTAGRAM_HANDLE", "")),
        instagram_name=env.get("INSTAGRAM_NAME", "").strip() or defaults.instagram_name,
        edit_auth=edit_auth,
        access_team_domain=read_team_domain(env.get("ACCESS_TEAM_DOMAIN", "")),
        access_aud=env.get("ACCESS_AUD", "").strip(),
        access_emails=read_emails(env.get("ACCESS_EMAILS", "")),
        ingest_token=env.get("INGEST_TOKEN", "").strip(),
        ruck_workout_types=workout_types or defaults.ruck_workout_types,
        default_pack_lb=default_pack_lb,
        terrain_dir=env.get("TERRAIN_DIR", "").strip() or defaults.terrain_dir,
        hide_route_ends=env.get("HIDE_ROUTE_ENDS", "").strip() == "1",
        map_tile_url=read_tile_url(env.get("MAP_TILE_URL", "")),
        map_credit=env.get("MAP_CREDIT", "").strip() or defaults.map_credit,
        tile_dir=env.get("TILE_DIR", "").strip() or defaults.tile_dir,
        backup_dir=env.get("BACKUP_DIR", "").strip() or defaults.backup_dir,
        photo_dir=env.get("PHOTO_DIR", "").strip() or defaults.photo_dir,
        strava_client_id=env.get("STRAVA_CLIENT_ID", "").strip(),
        strava_client_secret=env.get("STRAVA_CLIENT_SECRET", "").strip(),
        strava_refresh_token=env.get("STRAVA_REFRESH_TOKEN", "").strip(),
        past_goals=read_past_goals(env.get("PAST_GOALS", "")),
        today_override=date.fromisoformat(today_text) if today_text else None,
        demo=env.get("RUCK_DEMO", "").strip() == "1",
    )
