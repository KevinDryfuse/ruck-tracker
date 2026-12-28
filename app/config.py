"""Settings for the app. Each value comes from an environment variable."""

from __future__ import annotations

import os
from dataclasses import dataclass
from zoneinfo import ZoneInfo


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///./data/ruck.db"
    timezone: str = "America/New_York"
    goal_year: int = 2027
    goal_miles: float = 1500.0
    site_title: str = "Fifteen Hundred"
    site_tagline: str = "a ruck journal"

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)


def load_settings() -> Settings:
    """Read the settings from the environment. Use the defaults for missing values."""
    env = os.environ
    defaults = Settings()
    return Settings(
        database_url=env.get("DATABASE_URL", defaults.database_url),
        timezone=env.get("RUCK_TZ", defaults.timezone),
        goal_year=int(env.get("GOAL_YEAR", defaults.goal_year)),
        goal_miles=float(env.get("GOAL_MILES", defaults.goal_miles)),
        site_title=env.get("SITE_TITLE", defaults.site_title),
        site_tagline=env.get("SITE_TAGLINE", defaults.site_tagline),
    )
