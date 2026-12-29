"""The pages each visitor can open."""

from __future__ import annotations

import asyncio
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, HTMLResponse, Response

from app import gear, peek, rucks, tally, tiles
from app.goal import goal_status
from app.photos import photo_path
from app.sketch import shared_sketch
from app.tiles import map_path
from app.trail import build_trail

router = APIRouter()

# Sizes the tally page needs to draw its charts.
TALLY_PLOT = {
    "top": tally.PLOT_TOP,
    "height": tally.PLOT_HEIGHT,
    "baseline": tally.BASELINE,
    "chart_height": tally.CHART_HEIGHT,
    "cell": tally.CELL,
    "month_width": tally.MONTH_WIDTH,
    "month_height": tally.MONTH_HEIGHT,
}


def render(request: Request, template: str, context: dict, status_code: int = 200) -> HTMLResponse:
    return request.app.state.templates.TemplateResponse(request, template, context, status_code=status_code)


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/", response_class=HTMLResponse)
def trailhead(request: Request) -> HTMLResponse:
    state = request.app.state
    settings = state.settings

    with state.open_session() as session:
        miles_done = rucks.miles_in_year(session, settings.goal_year)
        # The Trailhead is about the goal year and the year before it. A pull of an old year stays in the log.
        recent = rucks.recent_rucks(session, limit=5, since=date(settings.goal_year - 1, 1, 1))
        peeks = peek.peeks(session, recent, settings)
        past = [
            {"year": year, "goal": miles, "miles": rucks.miles_in_year(session, year)}
            for year, miles in settings.past_goals
            if year != settings.goal_year
        ]

    status = goal_status(
        year=settings.goal_year,
        target_miles=settings.goal_miles,
        miles_done=miles_done,
        today=state.local_today(),
    )
    return render(
        request,
        "trailhead.html",
        {
            "here": "trailhead",
            "goal": status,
            "trail": build_trail(status),
            "recent": recent,
            "peeks": peeks,
            # A past year shows after its first ruck.
            "past": [entry for entry in past if entry["miles"] > 0],
        },
    )


@router.get("/rucks", response_class=HTMLResponse)
def log(request: Request, year: int | None = None) -> HTMLResponse:
    state = request.app.state

    with state.open_session() as session:
        years = rucks.years_with_rucks(session)
        if year is None:
            # Open on the newest year that has a ruck. Use the goal year for an empty log.
            year = years[0] if years else state.settings.goal_year
        months = rucks.months_in_year(session, year)
        peeks = peek.peeks(session, [ruck for month in months for ruck in month.rucks], state.settings)

    return render(
        request,
        "log.html",
        {
            "here": "log",
            "year": year,
            "years": years,
            "months": months,
            "peeks": peeks,
            "ruck_count": sum(len(month.rucks) for month in months),
            "year_miles": sum(month.miles for month in months),
        },
    )


@router.get("/tally", response_class=HTMLResponse)
def tally_page(request: Request, year: int | None = None) -> HTMLResponse:
    state = request.app.state
    settings = state.settings

    if year is None:
        year = settings.goal_year
    if not 1900 <= year <= 2200:
        raise HTTPException(status_code=404)

    with state.open_session() as session:
        # The goal year is in the list before its first ruck.
        years = sorted({*rucks.years_with_rucks(session), settings.goal_year}, reverse=True)
        outings = [
            tally.Outing(ruck_id=ruck.id, day=ruck.local_date, miles=ruck.miles, climb_ft=ruck.climb_ft)
            for ruck in rucks.rucks_in_year(session, year)
        ]

    # A year with a goal has a pace to draw.
    target = settings.goal_for(year)
    return render(
        request,
        "tally.html",
        {
            "here": "tally",
            "year": year,
            "years": years,
            "tally": tally.build_tally(outings, year, state.local_today(), target),
            "goal_miles": target,
            "plot": TALLY_PLOT,
        },
    )


@router.get("/rucks/{ruck_id}", response_class=HTMLResponse)
def ruck_page(request: Request, ruck_id: int) -> HTMLResponse:
    state = request.app.state

    with state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        if ruck is None:
            raise HTTPException(status_code=404)
        number = rucks.page_number(session, ruck)
        before, after = rucks.neighbours(session, ruck)
        shown = list(ruck.photos)
        shoes = gear.get_gear(session, ruck.shoes_id) if ruck.shoes_id is not None else None
        # The map of the route. None unless the desk shared it.
        sketch = shared_sketch(session, ruck.id, state.settings)

    return render(
        request,
        "ruck.html",
        {
            "here": "log",
            "ruck": ruck,
            "photos": shown,
            "shoes": shoes,
            "sketch": sketch,
            "page_number": number,
            "before": before,
            "after": after,
        },
    )


@router.get("/gear", response_class=HTMLResponse)
def gear_page(request: Request) -> HTMLResponse:
    with request.app.state.open_session() as session:
        shelf = gear.build_shelf(session)
    return render(request, "gear.html", {"here": "gear", "shelf": shelf, "kinds": gear.KIND_NAMES})


async def made_small(folder: Path, file_name: str) -> Path | None:
    """Make the small picture that a list wants. Return its file.

    None when too many pictures wait, when the picture is not ready in time,
    or when the tile server is out of reach.
    """
    work = tiles.start_small(folder, file_name)
    if work is None:
        return None
    try:
        # The work goes on when the wait ends. The next visit gets the picture.
        made = await asyncio.wait_for(asyncio.shield(asyncio.wrap_future(work)), tiles.WAIT_S)
    except TimeoutError:
        return None
    return await run_in_threadpool(map_path, folder, file_name) if made else None


@router.get("/maps/{file_name}")
async def map_file(request: Request, file_name: str) -> Response:
    """The picture of the real map under a route. Its name is long and random, like the name of a photo.

    The page of a ruck makes its picture before it shows the address. A list does not.
    The app makes the small picture of a line when a browser first asks for it.
    """
    folder = Path(request.app.state.settings.tile_dir)
    path = await run_in_threadpool(map_path, folder, file_name)
    if path is None:
        if not tiles.is_wanted(folder, file_name):
            raise HTTPException(status_code=404)
        path = await made_small(folder, file_name)
        if path is None:
            # No picture now. Give one clear pixel: the line shows alone, and the browser draws no broken picture.
            # Keep the pixel out of each cache, so the next visit asks again.
            return Response(tiles.blank_picture(), media_type="image/webp", headers={"Cache-Control": "no-store"})
    # "private" keeps the picture out of shared caches.
    return FileResponse(
        path,
        media_type="image/webp",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.get("/photos/{file_name}")
def photo_file(request: Request, file_name: str) -> FileResponse:
    path = photo_path(Path(request.app.state.settings.photo_dir), file_name)
    if path is None:
        raise HTTPException(status_code=404)
    # The browser can keep the file: a name never gets a new picture.
    # "private" keeps it out of shared caches, so a deleted photo is gone from the site at once.
    return FileResponse(
        path,
        media_type="image/jpeg",
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )
