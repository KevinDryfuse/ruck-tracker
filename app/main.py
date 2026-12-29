"""Build the web app."""

from __future__ import annotations

import hashlib
import logging
import threading
from collections.abc import Callable
from contextlib import asynccontextmanager
from datetime import date, datetime
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import sessionmaker
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import admin, ingest, pages
from app.access import AccessCheck, build_access_check
from app.backup import Backups, database_file
from app.config import EDIT_AUTH_ACCESS, Settings, load_settings
from app.db import make_engine
from app.formatting import FILTERS
from app.sketch import warm_small_maps

log = logging.getLogger("ruck.main")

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

ERROR_HEADINGS = {
    403: "This gate is locked",
    404: "Off the trail",
    413: "Too much for one load",
}

# Show our own messages for these errors. Hide the stock ones, like "Not Found".
OWN_MESSAGES = {403, 413}


def asset_version() -> str:
    """Make a short tag from the stylesheet. A new tag makes browsers load the new file."""
    css = (APP_DIR / "static" / "css" / "site.css").read_bytes()
    return hashlib.sha1(css).hexdigest()[:8]


def create_app(
    settings: Settings | None = None,
    *,
    today: Callable[[], date] | None = None,
    access: AccessCheck | None = None,
) -> FastAPI:
    """Build the app. Tests give their own settings, date and sign-in check."""
    settings = settings or load_settings()
    if access is None and settings.edit_auth == EDIT_AUTH_ACCESS:
        access = build_access_check(settings)
    engine = make_engine(settings.database_url)

    def local_today() -> date:
        if today is not None:
            return today()
        if settings.today_override is not None:
            return settings.today_override
        return datetime.now(settings.tz).date()

    templates = Jinja2Templates(directory=APP_DIR / "templates")
    templates.env.filters.update(FILTERS)
    templates.env.globals["site"] = {
        "title": settings.site_title,
        "tagline": settings.site_tagline,
        "instagram_url": settings.instagram_url,
        "instagram_name": settings.instagram_name,
        "demo": settings.demo,
        # Who made the tiles of the real map under a route.
        "map_credit": settings.map_credit,
        "map_credit_url": settings.map_credit_url,
    }
    templates.env.globals["asset_version"] = asset_version()

    def warm_up() -> None:
        try:
            warm_small_maps(app.state.open_session, settings)
        except Exception:
            # A list of rucks draws its small maps when it opens. It is only slower the first time.
            log.exception("The small maps are not ready.")

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        # Draw the small maps off to the side. The start of the app does not wait for them.
        app.state.warm_up = threading.Thread(target=warm_up, name="warm-small-maps", daemon=True)
        app.state.warm_up.start()
        yield

    # The API docs pages are off. This site has pages, not a public API.
    app = FastAPI(
        title=settings.site_title, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan
    )
    app.state.settings = settings
    # The sign-in check for the edit pages. None means the edit pages stay locked.
    app.state.access = access
    app.state.engine = engine
    app.state.open_session = sessionmaker(engine, expire_on_commit=False)
    app.state.local_today = local_today
    # Copies the database and the photos after each change to a ruck.
    app.state.backups = Backups(
        database_file(settings.database_url), Path(settings.backup_dir), Path(settings.photo_dir), Path(settings.tile_dir)
    )
    app.state.templates = templates

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    app.include_router(pages.router)
    app.include_router(admin.router)
    app.include_router(ingest.router)

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        if request.url.path.startswith(("/admin", "/ingest")):
            # Keep the edit pages and the import out of shared caches and search results.
            response.headers.setdefault("Cache-Control", "no-store")
            response.headers.setdefault("X-Robots-Tag", "noindex")
        return response

    @app.exception_handler(StarletteHTTPException)
    async def show_error_page(request: Request, error: StarletteHTTPException) -> HTMLResponse:
        return templates.TemplateResponse(
            request,
            "error.html",
            {
                "here": None,
                "status_code": error.status_code,
                "heading": ERROR_HEADINGS.get(error.status_code, "Something went wrong"),
                "detail": error.detail if error.status_code in OWN_MESSAGES else None,
            },
            status_code=error.status_code,
        )

    return app
