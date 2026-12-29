"""The edit pages. Each address here starts with /admin."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse

from app import rucks
from app.auth import refuse_cross_site_writes, require_editor
from app.forms import RuckForm, blank_form, form_for, parse_ruck_form
from app.models import SOURCE_MANUAL, Ruck
from app.pages import render

# Each page here checks the visitor first. Sign-in guards one address: /admin.
router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_editor), Depends(refuse_cross_site_writes)],
)

SEE_OTHER = 303


def show_form(request: Request, form: RuckForm, *, ruck: Ruck | None, status_code: int = 200) -> HTMLResponse:
    return render(
        request,
        "admin/ruck_form.html",
        {"here": "admin", "form": form, "ruck": ruck},
        status_code=status_code,
    )


def copy_database(request: Request) -> None:
    """Copy the database after a change to a ruck."""
    state = request.app.state
    state.backups.after_change(state.local_today())


async def read_form(request: Request) -> RuckForm:
    raw = await request.form()
    text = {name: value for name, value in raw.items() if isinstance(value, str)}
    return parse_ruck_form(text, request.app.state.settings.tz)


@router.get("", response_class=HTMLResponse)
def desk(request: Request) -> HTMLResponse:
    state = request.app.state
    with state.open_session() as session:
        recent = rucks.recent_rucks(session, limit=50)
        from_health = rucks.recent_health_workouts(session, limit=10)
    return render(
        request,
        "admin/desk.html",
        {
            "here": "admin",
            "recent": recent,
            "from_health": from_health,
            "import_ready": state.settings.ingest_ready,
            "copies": state.backups.status(),
        },
    )


@router.get("/rucks/new", response_class=HTMLResponse)
def new_ruck(request: Request) -> HTMLResponse:
    state = request.app.state
    with state.open_session() as session:
        pack_lb = rucks.last_pack_weight(session)
    if pack_lb is None:
        pack_lb = state.settings.assumed_pack_lb
    return show_form(request, blank_form(state.local_today(), pack_lb), ruck=None)


@router.post("/rucks/new", response_class=HTMLResponse)
async def create_ruck(request: Request):
    form = await read_form(request)
    if not form.ok:
        return show_form(request, form, ruck=None, status_code=422)

    with request.app.state.open_session() as session:
        ruck = Ruck(source=SOURCE_MANUAL)
        form.data.apply_to(ruck)
        session.add(ruck)
        session.commit()
        ruck_id = ruck.id

    await run_in_threadpool(copy_database, request)
    return RedirectResponse(f"/rucks/{ruck_id}", status_code=SEE_OTHER)


@router.get("/rucks/{ruck_id}/edit", response_class=HTMLResponse)
def edit_ruck(request: Request, ruck_id: int) -> HTMLResponse:
    state = request.app.state
    with state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
    if ruck is None:
        raise HTTPException(status_code=404)
    return show_form(request, form_for(ruck, state.settings.tz), ruck=ruck)


@router.post("/rucks/{ruck_id}/edit", response_class=HTMLResponse)
async def update_ruck(request: Request, ruck_id: int):
    form = await read_form(request)

    with request.app.state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        if ruck is None:
            raise HTTPException(status_code=404)
        if not form.ok:
            return show_form(request, form, ruck=ruck, status_code=422)
        form.data.apply_to(ruck)
        session.commit()

    await run_in_threadpool(copy_database, request)
    return RedirectResponse(f"/rucks/{ruck_id}", status_code=SEE_OTHER)


@router.post("/rucks/{ruck_id}/delete")
def delete_ruck(request: Request, ruck_id: int) -> RedirectResponse:
    with request.app.state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        if ruck is None:
            raise HTTPException(status_code=404)
        session.delete(ruck)
        session.commit()

    copy_database(request)
    return RedirectResponse("/admin", status_code=SEE_OTHER)
