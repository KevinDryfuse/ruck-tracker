"""The edit pages. Each address here starts with /admin."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, RedirectResponse
from starlette.datastructures import FormData, UploadFile

from app import photos, rucks
from app.auth import refuse_cross_site_writes, require_editor
from app.forms import RuckForm, blank_form, form_for, parse_ruck_form
from app.models import SOURCE_MANUAL, Photo, Ruck
from app.pages import render

# Each page here checks the visitor first. Sign-in guards one address: /admin.
router = APIRouter(
    prefix="/admin",
    dependencies=[Depends(require_editor), Depends(refuse_cross_site_writes)],
)

SEE_OTHER = 303

UPLOAD_TOO_LARGE = "That upload is too large. Send fewer photos at a time."
PICK_AGAIN = "Pick the photos again. The app did not keep them."


def show_form(
    request: Request,
    form: RuckForm,
    *,
    ruck: Ruck | None,
    shown: list[Photo] | None = None,
    typed: dict[str, str] | None = None,
    photo_problem: str | None = None,
    refused: int = 0,
    status_code: int = 200,
) -> HTMLResponse:
    return render(
        request,
        "admin/ruck_form.html",
        {
            "here": "admin",
            "form": form,
            "ruck": ruck,
            # The photos the ruck has now.
            "photos": shown or [],
            # The captions and removals as typed. They come back with a form that has a mistake.
            "typed": typed or {},
            "photo_problem": photo_problem,
            # How many files of the last upload the app refused.
            "refused": refused,
            "max_photos": photos.MAX_FILES,
        },
        status_code=status_code,
    )


def copy_changes(request: Request, removed: list[str] | None = None) -> None:
    """Copy the database and the photos after a change to a ruck."""
    state = request.app.state
    state.backups.after_change(state.local_today(), removed_photos=removed or ())


def photo_folder(request: Request) -> Path:
    return Path(request.app.state.settings.photo_dir)


async def read_upload(request: Request) -> FormData:
    """Read the form and its photos. Refuse an upload that is too large before the app reads it."""
    length = request.headers.get("content-length", "")
    if not length.isdigit():
        raise HTTPException(status_code=411)
    if int(length) > photos.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail=UPLOAD_TOO_LARGE)
    # The app counts the files itself, so it can say how many are too many.
    return await request.form(max_files=1000)


def text_fields(raw: FormData) -> dict[str, str]:
    return {name: value for name, value in raw.items() if isinstance(value, str)}


def uploads_in(raw: FormData) -> list[UploadFile]:
    """The files the visitor picked. A form with no file picked sends one empty part."""
    return [item for item in raw.getlist("photos") if isinstance(item, UploadFile) and item.filename]


def photo_problem(form: RuckForm, uploads: list[UploadFile]) -> str | None:
    """Why the app keeps none of the photos of this upload. None when it can keep them."""
    if len(uploads) > photos.MAX_FILES:
        return f"Send {photos.MAX_FILES} photos or fewer at a time."
    if uploads and not form.ok:
        return PICK_AGAIN
    return None


def save_uploads(folder: Path, uploads: list[UploadFile]) -> tuple[list[photos.SavedPhoto], int]:
    """Save each picture. Return the saved photos, and how many files the app refused."""
    small_enough = [upload for upload in uploads if (upload.size or 0) <= photos.MAX_FILE_BYTES]
    saved, refused = photos.save_photos([upload.file for upload in small_enough], folder)
    return saved, refused + len(uploads) - len(small_enough)


def add_photos(ruck: Ruck, saved: list[photos.SavedPhoto]) -> None:
    """Put the new photos after the photos the ruck has."""
    first = max((photo.position for photo in ruck.photos), default=-1) + 1
    for offset, item in enumerate(saved):
        ruck.photos.append(Photo(name=item.name, width=item.width, height=item.height, position=first + offset))


def change_photos(ruck: Ruck, typed: dict[str, str]) -> list[str]:
    """Take the captions and the removals from the form. Return the name of each photo removed."""
    removed = []
    for photo in list(ruck.photos):
        if typed.get(f"remove_{photo.id}"):
            removed.append(photo.name)
            ruck.photos.remove(photo)
        elif f"caption_{photo.id}" in typed:
            photo.caption = photos.tidy_caption(typed[f"caption_{photo.id}"])
    return removed


def after_save(ruck_id: int, refused: int) -> RedirectResponse:
    """Go to the page of the ruck. Go back to the form when the app refused a photo."""
    if refused:
        return RedirectResponse(f"/admin/rucks/{ruck_id}/edit?refused={refused}#photos", status_code=SEE_OTHER)
    return RedirectResponse(f"/rucks/{ruck_id}", status_code=SEE_OTHER)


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
    state = request.app.state
    raw = await read_upload(request)
    uploads = uploads_in(raw)
    form = parse_ruck_form(text_fields(raw), state.settings.tz)
    problem = photo_problem(form, uploads)
    if problem or not form.ok:
        return show_form(request, form, ruck=None, photo_problem=problem, status_code=422)

    folder = photo_folder(request)
    saved, refused = await run_in_threadpool(save_uploads, folder, uploads)
    try:
        with state.open_session() as session:
            ruck = Ruck(source=SOURCE_MANUAL)
            form.data.apply_to(ruck)
            add_photos(ruck, saved)
            session.add(ruck)
            session.commit()
            ruck_id = ruck.id
    except BaseException:
        # No ruck has these files. Leave none of them behind.
        photos.delete_photos(folder, [item.name for item in saved])
        raise

    await run_in_threadpool(copy_changes, request)
    return after_save(ruck_id, refused)


@router.get("/rucks/{ruck_id}/edit", response_class=HTMLResponse)
def edit_ruck(request: Request, ruck_id: int, refused: str = "") -> HTMLResponse:
    state = request.app.state
    with state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        shown = list(ruck.photos) if ruck is not None else []
    if ruck is None:
        raise HTTPException(status_code=404)
    return show_form(
        request,
        form_for(ruck, state.settings.tz),
        ruck=ruck,
        shown=shown,
        refused=min(int(refused), photos.MAX_FILES) if refused.isdigit() else 0,
    )


@router.post("/rucks/{ruck_id}/edit", response_class=HTMLResponse)
async def update_ruck(request: Request, ruck_id: int):
    state = request.app.state
    raw = await read_upload(request)
    typed = text_fields(raw)
    uploads = uploads_in(raw)
    form = parse_ruck_form(typed, state.settings.tz)
    problem = photo_problem(form, uploads)

    with state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        if ruck is None:
            raise HTTPException(status_code=404)
        if problem or not form.ok:
            return show_form(
                request,
                form,
                ruck=ruck,
                shown=list(ruck.photos),
                typed=typed,
                photo_problem=problem,
                status_code=422,
            )

    folder = photo_folder(request)
    saved, refused = await run_in_threadpool(save_uploads, folder, uploads)
    try:
        with state.open_session() as session:
            ruck = rucks.get_ruck(session, ruck_id)
            if ruck is None:
                raise HTTPException(status_code=404)
            form.data.apply_to(ruck)
            removed = change_photos(ruck, typed)
            add_photos(ruck, saved)
            session.commit()
    except BaseException:
        # The ruck did not get these files. Leave none of them behind.
        photos.delete_photos(folder, [item.name for item in saved])
        raise

    photos.delete_photos(folder, removed)
    await run_in_threadpool(copy_changes, request, removed)
    return after_save(ruck_id, refused)


@router.post("/rucks/{ruck_id}/delete")
def delete_ruck(request: Request, ruck_id: int) -> RedirectResponse:
    with request.app.state.open_session() as session:
        ruck = rucks.get_ruck(session, ruck_id)
        if ruck is None:
            raise HTTPException(status_code=404)
        removed = [photo.name for photo in ruck.photos]
        session.delete(ruck)
        session.commit()

    photos.delete_photos(photo_folder(request), removed)
    copy_changes(request, removed)
    return RedirectResponse("/admin", status_code=SEE_OTHER)
