"""Who may use the edit pages."""

from __future__ import annotations

from urllib.parse import urlsplit

from fastapi import HTTPException, Request

from app.access import TOKEN_HEADER, AccessDenied
from app.config import EDIT_AUTH_LOCAL

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}

# Cloudflare adds these headers to each request it passes on.
CLOUDFLARE_HEADERS = ("cf-ray", "cf-connecting-ip")


def came_through_cloudflare(request: Request) -> bool:
    return any(name in request.headers for name in CLOUDFLARE_HEADERS)


def require_editor(request: Request) -> None:
    """Stop the request unless the visitor may edit."""
    settings = request.app.state.settings

    if settings.edit_auth == EDIT_AUTH_LOCAL:
        # Local mode trusts this PC. A visitor from the internet arrives through
        # Cloudflare, so refuse that visitor even when local mode is left on by mistake.
        if came_through_cloudflare(request):
            raise HTTPException(status_code=403, detail="The edit pages are closed from the internet.")
        return

    access = request.app.state.access
    if access is None:
        # A sign-in setting is missing. Refuse each visitor until all are there.
        raise HTTPException(status_code=403, detail="Sign-in is not set up yet.")

    try:
        request.state.editor = access.editor_for(request.headers.get(TOKEN_HEADER))
    except AccessDenied as denied:
        raise HTTPException(status_code=403, detail=str(denied)) from None


def refuse_cross_site_writes(request: Request) -> None:
    """Stop a form that another website sends to this one.

    The browser says where a request comes from. Trust a form only from this site.
    """
    if request.method in SAFE_METHODS:
        return

    fetch_site = request.headers.get("sec-fetch-site")
    if fetch_site is not None:
        if fetch_site not in ("same-origin", "none"):
            raise HTTPException(status_code=403, detail="That form came from a different website.")
        return

    # Older browsers send no Sec-Fetch-Site. Compare the Origin with this site instead.
    origin = request.headers.get("origin")
    if origin is not None and urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status_code=403, detail="That form came from a different website.")
