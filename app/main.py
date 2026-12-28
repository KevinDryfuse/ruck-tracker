"""The web app."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import sessionmaker

from app.config import Settings, load_settings
from app.db import make_engine
from app.goal import goal_status
from app.rucks import miles_in_year
from app.trail import build_trail

APP_DIR = Path(__file__).parent

# Let the browser load only what the pages use: files from this site and the Google fonts.
CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'self'",
        "style-src 'self' https://fonts.googleapis.com",
        "font-src https://fonts.gstatic.com",
        "img-src 'self' data:",
        "base-uri 'self'",
        "form-action 'self'",
        "frame-ancestors 'none'",
    ]
)


def fmt_miles(value: float, places: int = 1) -> str:
    return f"{value:,.{places}f}"


def fmt_whole(value: float) -> str:
    return f"{value:,.0f}"


def fmt_percent(value: float) -> str:
    return f"{value:.2f}%"


def asset_version() -> str:
    """Make a short tag from the stylesheet. A new tag makes browsers load the new file."""
    css = (APP_DIR / "static" / "css" / "site.css").read_bytes()
    return hashlib.sha1(css).hexdigest()[:8]


def create_app(
    settings: Settings | None = None,
    *,
    today: Callable[[], date] | None = None,
) -> FastAPI:
    """Build the app. Tests give their own settings and their own date."""
    settings = settings or load_settings()
    engine = make_engine(settings.database_url)
    open_session = sessionmaker(engine, expire_on_commit=False)

    def local_today() -> date:
        if today is not None:
            return today()
        return datetime.now(settings.tz).date()

    # The API docs pages are off. This site has pages, not a public API.
    app = FastAPI(title=settings.site_title, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings = settings
    app.state.engine = engine
    app.state.open_session = open_session

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")

    templates = Jinja2Templates(directory=APP_DIR / "templates")
    templates.env.filters["miles"] = fmt_miles
    templates.env.filters["whole"] = fmt_whole
    templates.env.filters["percent"] = fmt_percent
    templates.env.globals["site"] = {
        "title": settings.site_title,
        "tagline": settings.site_tagline,
    }
    templates.env.globals["asset_version"] = asset_version()

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        return response

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/", response_class=HTMLResponse)
    def trailhead(request: Request) -> HTMLResponse:
        with open_session() as session:
            miles_done = miles_in_year(session, settings.goal_year)

        status = goal_status(
            year=settings.goal_year,
            target_miles=settings.goal_miles,
            miles_done=miles_done,
            today=local_today(),
        )
        return templates.TemplateResponse(
            request,
            "trailhead.html",
            {"goal": status, "trail": build_trail(status)},
        )

    return app
