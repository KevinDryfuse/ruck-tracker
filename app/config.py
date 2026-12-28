"""Settings for the app. Each value comes from an environment variable."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import date
from zoneinfo import ZoneInfo

# The edit pages ask Cloudflare Access who the visitor is.
EDIT_AUTH_ACCESS = "access"
# The edit pages trust the PC. Use this only while the port is closed to the network.
EDIT_AUTH_LOCAL = "local"


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./data/ruck.db"
    timezone: str = "America/New_York"
    goal_year: int = 2027
    goal_miles: float = 1500.0
    site_title: str = "Fifteen Hundred"
    site_tagline: str = "a ruck journal"
    edit_auth: str = EDIT_AUTH_ACCESS
    # Pretend today is this date. For the demo and for screenshots.
    today_override: date | None = None
    # Show a "demo data" label on each page.
    demo: bool = False

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def load_settings() -> Settings:
    """Read the settings from the environment. Use the defaults for missing values."""
    env = os.environ
    defaults = Settings()

    edit_auth = env.get("EDIT_AUTH", defaults.edit_auth).strip().lower()
    if edit_auth not in (EDIT_AUTH_ACCESS, EDIT_AUTH_LOCAL):
        raise ValueError(f'EDIT_AUTH must be "access" or "local", not "{edit_auth}"')

    today_text = env.get("RUCK_TODAY", "").strip()

    return Settings(
        database_url=env.get("DATABASE_URL", defaults.database_url),
        timezone=env.get("RUCK_TZ", defaults.timezone),
        goal_year=int(env.get("GOAL_YEAR", defaults.goal_year)),
        goal_miles=float(env.get("GOAL_MILES", defaults.goal_miles)),
        site_title=env.get("SITE_TITLE", defaults.site_title),
        site_tagline=env.get("SITE_TAGLINE", defaults.site_tagline),
        edit_auth=edit_auth,
        today_override=date.fromisoformat(today_text) if today_text else None,
        demo=env.get("RUCK_DEMO", "").strip() == "1",
    )
