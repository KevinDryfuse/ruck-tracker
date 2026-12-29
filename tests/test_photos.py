"""Photos: the files, the upload at the desk, the page of a ruck and the copies."""

import io
import os
import time
from pathlib import Path

import pytest
from PIL import Image

from app import backup, photos
from app.backup import copy_new_photos, drop_old_removed_photos
from app.models import Photo
from app.photos import BadPhoto, photo_path, save_photo, tidy_caption

RUCK = {"date": "2027-03-01", "miles": "4.5", "pack_lb": "45", "title": "Night loop"}

# The EXIF tags a phone writes.
ORIENTATION = 0x0112
TAKEN_AT = 0x0132
MAKER = 0x010F
GPS = 0x8825


def picture(size=(1200, 900), colour=(40, 90, 60), mode="RGB") -> Image.Image:
    return Image.new(mode, size, colour)


def as_bytes(image: Image.Image, kind: str = "JPEG", **options) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, kind, **options)
    return buffer.getvalue()


def phone_jpeg(size=(1200, 900), orientation: int = 1) -> bytes:
    """A JPEG as a phone makes it: with the place, the time, and which way is up."""
    exif = Image.Exif()
    exif[ORIENTATION] = orientation
    exif[TAKEN_AT] = "2027:03:01 21:14:00"
    exif[MAKER] = "Phone maker"
    exif[GPS] = {1: "N", 2: (39.0, 4.0, 30.0), 3: "W", 4: (84.0, 30.0, 15.0)}
    return as_bytes(picture(size), exif=exif)


def upload(*files: bytes, name: str = "IMG.jpg") -> list:
    """The files of one upload, as the test client takes them."""
    return [("photos", (name, data, "image/jpeg")) for data in files]


def photo_files(app) -> list[str]:
    folder = Path(app.state.settings.photo_dir)
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


def all_photos(app) -> list[Photo]:
    with app.state.open_session() as session:
        return list(session.query(Photo).order_by(Photo.ruck_id, Photo.position, Photo.id))


def copies_in(app, folder: str) -> list[str]:
    path = Path(app.state.settings.backup_dir) / folder
    return sorted(item.name for item in path.iterdir()) if path.is_dir() else []


# ---------- The files ----------


def test_a_photo_becomes_two_smaller_files(tmp_path):
    saved = save_photo(io.BytesIO(as_bytes(picture((4000, 3000)))), tmp_path)

    assert (saved.width, saved.height) == (2000, 1500)
    assert sorted(path.name for path in tmp_path.iterdir()) == [f"{saved.name}-s.jpg", f"{saved.name}.jpg"]
    with Image.open(tmp_path / f"{saved.name}.jpg") as large:
        assert (large.format, large.size) == ("JPEG", (2000, 1500))
    with Image.open(tmp_path / f"{saved.name}-s.jpg") as small:
        assert (small.format, small.size) == ("JPEG", (720, 540))


def test_a_small_picture_is_not_made_larger(tmp_path):
    saved = save_photo(io.BytesIO(as_bytes(picture((300, 200)))), tmp_path)

    assert (saved.width, saved.height) == (300, 200)
    with Image.open(tmp_path / f"{saved.name}-s.jpg") as small:
        assert small.size == (300, 200)


def test_the_saved_files_hold_no_place_and_no_time(tmp_path):
    source = phone_jpeg()
    # The test picture has the details that a phone adds.
    with Image.open(io.BytesIO(source)) as original:
        assert original.getexif().get_ifd(GPS)
    assert b"Phone maker" in source

    saved = save_photo(io.BytesIO(source), tmp_path)

    for path in tmp_path.iterdir():
        data = path.read_bytes()
        with Image.open(io.BytesIO(data)) as copy:
            assert dict(copy.getexif()) == {}
            assert copy.getexif().get_ifd(GPS) == {}
        assert b"Exif" not in data
        assert b"Phone maker" not in data
        assert b"2027:03:01" not in data
    assert len(saved.name) == 32


def test_a_sideways_photo_is_turned_upright(tmp_path):
    # Orientation 6: the phone was held upright, and the picture is saved on its side.
    saved = save_photo(io.BytesIO(phone_jpeg((400, 200), orientation=6)), tmp_path)

    assert (saved.width, saved.height) == (200, 400)


def test_a_clear_background_becomes_white(tmp_path):
    clear = picture((60, 60), (0, 0, 0, 0), mode="RGBA")

    saved = save_photo(io.BytesIO(as_bytes(clear, "PNG")), tmp_path)

    with Image.open(tmp_path / f"{saved.name}.jpg") as copy:
        assert copy.mode == "RGB"
        assert min(copy.getpixel((30, 30))) > 250


def test_a_heic_photo_from_an_iphone_is_read(tmp_path):
    saved = save_photo(io.BytesIO(as_bytes(picture((800, 600)), "HEIF")), tmp_path)

    assert (saved.width, saved.height) == (800, 600)


@pytest.mark.parametrize(
    "data",
    [b"", b"not a picture", as_bytes(picture(), "GIF"), as_bytes(picture())[:500]],
    ids=["empty", "text", "gif", "half a jpeg"],
)
def test_a_file_that_is_no_photo_is_refused(tmp_path, data):
    with pytest.raises(BadPhoto):
        save_photo(io.BytesIO(data), tmp_path)

    assert list(tmp_path.iterdir()) == []


def test_a_picture_with_too_many_pixels_is_refused(tmp_path, monkeypatch):
    monkeypatch.setattr(photos, "MAX_PIXELS", 10_000)

    with pytest.raises(BadPhoto, match="too large"):
        save_photo(io.BytesIO(as_bytes(picture((200, 200)))), tmp_path)


def test_a_caption_is_one_tidy_line():
    assert tidy_caption("  The bridge \n  at night ") == "The bridge at night"
    assert tidy_caption("   ") is None
    assert len(tidy_caption("x" * 500)) == 200


def test_only_the_name_of_a_photo_file_gives_a_path(tmp_path):
    name = "0123456789abcdef0123456789abcdef"
    (tmp_path / f"{name}.jpg").write_bytes(b"large")
    (tmp_path / f"{name}-s.jpg").write_bytes(b"small")
    (tmp_path / "notes.txt").write_text("private")

    assert photo_path(tmp_path, f"{name}.jpg") == tmp_path / f"{name}.jpg"
    assert photo_path(tmp_path, f"{name}-s.jpg") == tmp_path / f"{name}-s.jpg"
    for bad in ("notes.txt", f"{name}.png", f"{name.upper()}.jpg", f"../{tmp_path.name}/{name}.jpg", "f" * 32 + ".jpg"):
        assert photo_path(tmp_path, bad) is None


def test_the_small_file_has_a_known_width():
    assert Photo(width=2000, height=1500).small_width == 720
    assert Photo(width=1500, height=2000).small_width == 540
    assert Photo(width=300, height=200).small_width == 300


# ---------- The upload at the desk ----------


def test_a_new_ruck_takes_photos(make_app, client_for):
    app = make_app()

    response = client_for(app).post(
        "/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), as_bytes(picture((900, 1200))))
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/rucks/1"
    first, second = all_photos(app)
    assert (first.position, first.width, first.height) == (0, 1200, 900)
    assert (second.position, second.width, second.height) == (1, 900, 1200)
    assert len(photo_files(app)) == 4


def test_a_heic_photo_goes_through_the_form(make_app, client_for):
    app = make_app()

    client_for(app).post(
        "/admin/rucks/new", data=RUCK, files=upload(as_bytes(picture((800, 600)), "HEIF"), name="IMG_0042.HEIC")
    )

    assert [(photo.width, photo.height) for photo in all_photos(app)] == [(800, 600)]


def test_a_ruck_with_no_photo_picked_saves_as_before(make_app, client_for, all_rucks):
    app = make_app()

    # A browser sends one empty file part when no file is picked.
    response = client_for(app).post(
        "/admin/rucks/new", data=RUCK, files=[("photos", ("", b"", "application/octet-stream"))]
    )

    assert response.headers["location"] == "/rucks/1"
    assert len(all_rucks(app)) == 1
    assert all_photos(app) == []
    assert photo_files(app) == []


def test_one_bad_file_does_not_stop_the_others(make_app, client_for):
    app = make_app()
    client = client_for(app)

    response = client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), b"my notes"))

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/rucks/1/edit?refused=1#photos"
    assert len(all_photos(app)) == 1
    assert "1 photo did not load." in client.get("/admin/rucks/1/edit?refused=1").text


def test_a_file_that_is_too_large_is_refused(make_app, client_for, monkeypatch):
    monkeypatch.setattr(photos, "MAX_FILE_BYTES", 100)
    app = make_app()

    response = client_for(app).post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))

    assert response.headers["location"] == "/admin/rucks/1/edit?refused=1#photos"
    assert photo_files(app) == []


def test_too_many_photos_at_a_time_saves_nothing(make_app, client_for, all_rucks, monkeypatch):
    monkeypatch.setattr(photos, "MAX_FILES", 2)
    app = make_app()

    response = client_for(app).post("/admin/rucks/new", data=RUCK, files=upload(*[phone_jpeg()] * 3))

    assert response.status_code == 422
    assert "Send 2 photos or fewer at a time." in response.text
    assert all_rucks(app) == []
    assert photo_files(app) == []


def test_a_form_with_a_mistake_keeps_no_photo(make_app, client_for, all_rucks):
    app = make_app()

    response = client_for(app).post("/admin/rucks/new", data={**RUCK, "miles": "far"}, files=upload(phone_jpeg()))

    assert response.status_code == 422
    assert "Pick the photos again." in response.text
    assert all_rucks(app) == []
    assert photo_files(app) == []


def test_an_upload_that_is_too_large_is_refused_unread(make_app, client_for, all_rucks, monkeypatch):
    monkeypatch.setattr(photos, "MAX_UPLOAD_BYTES", 1000)
    app = make_app()

    response = client_for(app).post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))

    assert response.status_code == 413
    assert "Too much for one load" in response.text
    assert "Send fewer photos at a time." in response.text
    assert all_rucks(app) == []


def test_the_locked_desk_takes_no_photo(locked_app, client_for):
    response = client_for(locked_app).post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))

    assert response.status_code == 403
    assert photo_files(locked_app) == []


def test_the_edit_form_shows_each_photo(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    page = client.get("/admin/rucks/1/edit").text

    assert 'enctype="multipart/form-data"' in page
    assert photo.small_url in page
    assert f'name="caption_{photo.id}"' in page
    assert f'name="remove_{photo.id}"' in page
    assert "did not load" not in page


def test_new_photos_go_after_the_photos_a_ruck_has(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(as_bytes(picture((640, 480)))))

    client.post("/admin/rucks/1/edit", data=RUCK, files=upload(as_bytes(picture((480, 640)))))

    assert [(photo.position, photo.width) for photo in all_photos(app)] == [(0, 640), (1, 480)]


def test_a_caption_is_saved_with_the_form(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    client.post("/admin/rucks/1/edit", data={**RUCK, f"caption_{photo.id}": "  The bridge   at night "})

    assert all_photos(app)[0].caption == "The bridge at night"
    page = client.get("/rucks/1").text
    assert "<figcaption>The bridge at night</figcaption>" in page
    assert 'alt="The bridge at night"' in page

    client.post("/admin/rucks/1/edit", data={**RUCK, f"caption_{photo.id}": ""})
    assert all_photos(app)[0].caption is None


def test_a_caption_shows_as_text_not_as_markup(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    client.post("/admin/rucks/1/edit", data={**RUCK, f"caption_{photo.id}": "<b>Cold</b>"})

    page = client.get("/rucks/1").text
    assert "<b>Cold</b>" not in page
    assert "&lt;b&gt;Cold&lt;/b&gt;" in page


def test_a_ticked_photo_is_removed_with_its_files(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), phone_jpeg()))
    gone, kept = all_photos(app)

    client.post("/admin/rucks/1/edit", data={**RUCK, f"remove_{gone.id}": "1"})

    assert [photo.id for photo in all_photos(app)] == [kept.id]
    assert photo_files(app) == [f"{kept.name}-s.jpg", f"{kept.name}.jpg"]
    assert gone.small_url not in client.get("/rucks/1").text


def test_a_mistake_in_the_form_keeps_what_was_typed_for_the_photos(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    response = client.post(
        "/admin/rucks/1/edit",
        data={**RUCK, "miles": "far", f"caption_{photo.id}": "Typed words", f"remove_{photo.id}": "1"},
    )

    assert response.status_code == 422
    assert 'value="Typed words"' in response.text
    assert "checked" in response.text
    # The app changed nothing.
    assert all_photos(app)[0].caption is None
    assert len(photo_files(app)) == 2


def test_the_form_of_one_ruck_cannot_change_a_photo_of_another(make_app, client_for, add_ruck):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)
    other = add_ruck(app, photo.created_at.date(), 3.0)

    client.post(
        f"/admin/rucks/{other}/edit",
        data={**RUCK, f"caption_{photo.id}": "Not mine", f"remove_{photo.id}": "1"},
    )

    (still_there,) = all_photos(app)
    assert still_there.caption is None
    assert len(photo_files(app)) == 2


def test_deleting_a_ruck_deletes_its_photos(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), phone_jpeg()))

    client.post("/admin/rucks/1/delete")

    assert all_photos(app) == []
    assert photo_files(app) == []


# ---------- The page of a ruck ----------


def test_the_page_of_a_ruck_shows_its_photos(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), phone_jpeg()))

    page = client.get("/rucks/1").text

    assert 'class="prints prints-two"' in page
    for photo in all_photos(app):
        assert f'href="{photo.large_url}"' in page
        assert f'src="{photo.small_url}"' in page
    assert 'alt="A photo from this ruck"' in page


def test_one_photo_shows_whole(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(as_bytes(picture((4000, 3000)))))
    (photo,) = all_photos(app)

    page = client.get("/rucks/1").text

    assert 'class="prints prints-one"' in page
    assert f"{photo.small_url} 720w, {photo.large_url} 2000w" in page


def test_a_ruck_with_no_photos_has_no_prints(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK)

    assert "prints" not in client.get("/rucks/1").text


def test_a_photo_file_is_served_with_no_hidden_details(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    for address, size in ((photo.small_url, (720, 540)), (photo.large_url, (1200, 900))):
        response = client.get(address)

        assert response.status_code == 200
        assert response.headers["content-type"] == "image/jpeg"
        # A shared cache must not keep a photo. A deleted photo is then gone from the site at once.
        assert response.headers["cache-control"].startswith("private")
        assert response.headers["x-content-type-options"] == "nosniff"
        assert b"Exif" not in response.content
        with Image.open(io.BytesIO(response.content)) as served:
            assert served.size == size


def test_the_photo_address_serves_only_photo_files(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    folder = Path(app.state.settings.photo_dir)
    (folder / "notes.txt").write_text("private")
    (folder.parent / "secret.jpg").write_bytes(b"private")

    for address in (
        "/photos/notes.txt",
        "/photos/..%2Fsecret.jpg",
        "/photos/%2E%2E%2Ftest.db",
        "/photos/" + "0" * 32 + ".jpg",
        "/photos/",
    ):
        assert client.get(address).status_code == 404, address


def test_a_removed_photo_is_gone_from_its_address(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    (photo,) = all_photos(app)

    client.post("/admin/rucks/1/edit", data={**RUCK, f"remove_{photo.id}": "1"})

    assert client.get(photo.small_url).status_code == 404
    assert client.get(photo.large_url).status_code == 404


# ---------- The copies ----------


def test_a_new_photo_goes_in_the_copies(make_app, client_for):
    app = make_app()
    client = client_for(app)

    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))

    assert copies_in(app, "photos") == photo_files(app)
    assert len(copies_in(app, "photos")) == 2
    assert "The copies hold 1 photo." in client.get("/admin").text


def test_a_removed_photo_is_set_aside_in_the_copies(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg(), phone_jpeg()))
    gone, kept = all_photos(app)

    client.post("/admin/rucks/1/edit", data={**RUCK, f"remove_{gone.id}": "1"})

    assert copies_in(app, "photos") == [f"{kept.name}-s.jpg", f"{kept.name}.jpg"]
    assert copies_in(app, "photos-removed") == [f"{gone.name}-s.jpg", f"{gone.name}.jpg"]


def test_the_photos_of_a_deleted_ruck_are_set_aside_in_the_copies(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))

    client.post("/admin/rucks/1/delete")

    assert copies_in(app, "photos") == []
    assert len(copies_in(app, "photos-removed")) == 2


def test_a_removed_photo_leaves_the_copies_after_thirty_days(tmp_path):
    name = "0123456789abcdef0123456789abcdef"
    old = tmp_path / f"{name}.jpg"
    new = tmp_path / f"{name}-s.jpg"
    other = tmp_path / "notes.txt"
    for path in (old, new, other):
        path.write_bytes(b"x")
    now = time.time()
    long_ago = now - 31 * 86400
    os.utime(old, (long_ago, long_ago))
    os.utime(other, (long_ago, long_ago))

    dropped = drop_old_removed_photos(tmp_path, now)

    assert dropped == [old]
    assert sorted(path.name for path in tmp_path.iterdir()) == [new.name, other.name]


def test_an_empty_photo_folder_costs_no_copy(tmp_path):
    name = "0123456789abcdef0123456789abcdef"
    copies = tmp_path / "copies"
    copies.mkdir()
    (copies / f"{name}.jpg").write_bytes(b"the last copy")
    empty = tmp_path / "photos"
    empty.mkdir()

    assert copy_new_photos(empty, copies) == 0
    assert copy_new_photos(tmp_path / "nowhere", copies) == 0

    assert (copies / f"{name}.jpg").read_bytes() == b"the last copy"


def test_only_photo_files_go_in_the_copies(tmp_path):
    name = "0123456789abcdef0123456789abcdef"
    source = tmp_path / "photos"
    source.mkdir()
    (source / f"{name}.jpg").write_bytes(b"large")
    (source / ".gitkeep").write_bytes(b"")
    (source / "notes.txt").write_text("private")

    assert copy_new_photos(source, tmp_path / "copies") == 1
    # A second run has nothing new.
    assert copy_new_photos(source, tmp_path / "copies") == 0

    assert [path.name for path in (tmp_path / "copies").iterdir()] == [f"{name}.jpg"]


def test_the_command_copies_the_photos_too(make_app, client_for, monkeypatch, tmp_path):
    app = make_app()
    client_for(app).post("/admin/rucks/new", data=RUCK, files=upload(phone_jpeg()))
    settings = app.state.settings
    monkeypatch.setenv("DATABASE_URL", settings.database_url)
    monkeypatch.setenv("PHOTO_DIR", settings.photo_dir)
    monkeypatch.setenv("BACKUP_DIR", (tmp_path / "by-hand").as_posix())
    monkeypatch.setenv("EDIT_AUTH", "local")

    assert backup.main([]) == 0

    assert sorted(path.name for path in (tmp_path / "by-hand" / "photos").iterdir()) == photo_files(app)
