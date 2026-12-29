import sqlite3
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

import pytest

from app import backup
from app.backup import Backups, copy_database, database_file, list_copies, prune
from tests.test_health import WORKOUT
from tests.test_ingest import TOKEN, send

TODAY = date(2027, 3, 1)
RUCK = {"date": "2027-03-01", "miles": "4.5", "pack_lb": "45", "title": "Night loop"}


def make_database(path: Path, *names: str) -> Path:
    """Write a small database with one table of names."""
    with closing(sqlite3.connect(path)) as db:
        db.execute("create table trail (name text)")
        db.executemany("insert into trail values (?)", [(name,) for name in names])
        db.commit()
    return path


def names_in(path: Path) -> list[str]:
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute("select name from trail order by name")]


def titles_in(path: Path) -> list[str]:
    """The titles of the rucks in a copy of the app database."""
    with closing(sqlite3.connect(path)) as db:
        return [row[0] for row in db.execute("select title from rucks order by id")]


def copy_names(app) -> list[str]:
    folder = Path(app.state.settings.backup_dir)
    return sorted(path.name for path in folder.iterdir()) if folder.is_dir() else []


def copy_for_today(app) -> Path:
    return Path(app.state.settings.backup_dir) / "ruck-2027-03-01.db"


# ---------- Which file ----------


def test_the_database_file_comes_from_the_address():
    assert database_file("sqlite:////app/data/ruck.db") == Path("/app/data/ruck.db")
    assert database_file("sqlite:///./data/ruck.db") == Path("./data/ruck.db")


@pytest.mark.parametrize("address", ["sqlite://", "sqlite:///:memory:", "postgresql://host/ruck"])
def test_a_database_with_no_file_has_no_copy(address):
    assert database_file(address) is None


# ---------- One copy ----------


def test_a_copy_holds_the_same_rows(tmp_path):
    source = make_database(tmp_path / "live.db", "Devou", "Big Bone")
    target = tmp_path / "copies" / "ruck-2027-03-01.db"

    copy_database(source, target)

    assert names_in(target) == ["Big Bone", "Devou"]
    assert [path.name for path in target.parent.iterdir()] == ["ruck-2027-03-01.db"]


def test_a_later_copy_on_the_same_day_replaces_the_first(tmp_path):
    source = make_database(tmp_path / "live.db", "Devou")
    backups = Backups(source, tmp_path / "copies")
    backups.copy_now(TODAY)

    with closing(sqlite3.connect(source)) as db:
        db.execute("insert into trail values ('Big Bone')")
        db.commit()
    copy = backups.copy_now(TODAY)

    assert names_in(copy) == ["Big Bone", "Devou"]
    assert len(list_copies(tmp_path / "copies")) == 1


def test_no_database_file_means_no_copy(tmp_path):
    backups = Backups(tmp_path / "live.db", tmp_path / "copies")

    assert backups.copy_now(TODAY) is None
    # The try must not make an empty database either.
    assert not (tmp_path / "live.db").exists()
    assert not (tmp_path / "copies").exists()


def test_a_failed_copy_keeps_the_last_good_copy(tmp_path):
    source = make_database(tmp_path / "live.db", "Devou")
    backups = Backups(source, tmp_path / "copies")
    backups.copy_now(TODAY)

    source.write_bytes(b"this is not a database any more")
    backups.after_change(TODAY)

    assert backups.failed
    assert backups.status().failed
    assert names_in(tmp_path / "copies" / "ruck-2027-03-01.db") == ["Devou"]
    assert [path.name for path in (tmp_path / "copies").iterdir()] == ["ruck-2027-03-01.db"]


def test_a_good_copy_clears_the_failed_mark(tmp_path):
    source = make_database(tmp_path / "live.db", "Devou")
    backups = Backups(source, tmp_path / "copies")
    backups.failed = True

    backups.after_change(TODAY)

    assert not backups.status().failed


# ---------- Which copies stay ----------


def touch_copies(folder: Path, first: date, days: int) -> None:
    folder.mkdir(exist_ok=True)
    for offset in range(days):
        (folder / f"ruck-{first + timedelta(days=offset)}.db").write_bytes(b"")


def test_copies_are_listed_newest_first(tmp_path):
    touch_copies(tmp_path, date(2027, 1, 30), 3)
    (tmp_path / "notes.txt").write_text("not a copy")
    (tmp_path / "ruck-2027-13-45.db").write_bytes(b"")

    assert [copy.day for copy in list_copies(tmp_path)] == [date(2027, 2, 1), date(2027, 1, 31), date(2027, 1, 30)]


def test_a_folder_that_is_not_there_has_no_copies(tmp_path):
    assert list_copies(tmp_path / "nowhere") == []


def test_old_copies_go_but_the_first_of_each_month_stays(tmp_path):
    # 40 days of copies: 1 January to 9 February.
    touch_copies(tmp_path, date(2027, 1, 1), 40)

    removed = prune(tmp_path)

    days = [copy.day for copy in list_copies(tmp_path)]
    # The newest 30 are 11 January to 9 February. The first of January stays too.
    assert len(days) == 31
    assert days[-1] == date(2027, 1, 1)
    assert days[-2] == date(2027, 1, 11)
    assert sorted(path.name for path in removed) == [f"ruck-2027-01-{day:02d}.db" for day in range(2, 11)]


def test_a_copy_with_a_given_name_stays(tmp_path):
    touch_copies(tmp_path, date(2027, 1, 1), 40)
    (tmp_path / "ruck-before-0003.db").write_bytes(b"")

    prune(tmp_path)

    assert (tmp_path / "ruck-before-0003.db").exists()


# ---------- The app copies after a change ----------


def test_saving_a_ruck_copies_the_database(make_app, client_for):
    app = make_app()

    client_for(app).post("/admin/rucks/new", data=RUCK)

    assert copy_names(app) == ["ruck-2027-03-01.db"]
    assert titles_in(copy_for_today(app)) == ["Night loop"]


def test_changing_a_ruck_copies_the_database_again(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK)

    client.post("/admin/rucks/1/edit", data={**RUCK, "title": "Dawn loop"})

    assert titles_in(copy_for_today(app)) == ["Dawn loop"]


def test_deleting_a_ruck_copies_the_database_again(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK)

    client.post("/admin/rucks/1/delete")

    assert titles_in(copy_for_today(app)) == []


def test_a_form_with_a_mistake_makes_no_copy(make_app, client_for):
    app = make_app()

    client_for(app).post("/admin/rucks/new", data={**RUCK, "miles": "far"})

    assert copy_names(app) == []


def test_an_import_with_a_new_ruck_copies_the_database(make_app, client_for):
    app = make_app(ingest_token=TOKEN)

    send(client_for(app), WORKOUT)

    assert copy_names(app) == ["ruck-2027-03-01.db"]


def test_an_import_with_nothing_new_makes_no_copy(make_app, client_for):
    app = make_app(ingest_token=TOKEN)
    client = client_for(app)
    send(client, WORKOUT)
    copy_for_today(app).unlink()

    send(client, WORKOUT, {**WORKOUT, "id": "run-1", "name": "Outdoor Run"})

    assert copy_names(app) == []


def test_an_import_that_adds_a_route_copies_the_database(make_app, client_for):
    app = make_app(ingest_token=TOKEN)
    client = client_for(app)
    send(client, {**WORKOUT, "route": []})
    copy_for_today(app).unlink()

    send(client, WORKOUT)

    assert copy_names(app) == ["ruck-2027-03-01.db"]


def test_a_refused_import_makes_no_copy(make_app, client_for):
    app = make_app(ingest_token=TOKEN)

    send(client_for(app), WORKOUT, headers={})

    assert copy_names(app) == []


def test_a_failed_copy_does_not_fail_the_save(make_app, client_for, all_rucks, tmp_path):
    # A file stands where the folder must be, so the copy cannot be written.
    blocked = tmp_path / "blocked"
    blocked.write_text("in the way")
    app = make_app(backup_dir=blocked.as_posix())
    client = client_for(app)

    response = client.post("/admin/rucks/new", data=RUCK)

    assert response.status_code == 303
    assert len(all_rucks(app)) == 1
    assert "The last copy failed." in client.get("/admin").text


# ---------- The desk ----------


def test_the_desk_says_there_is_no_copy_yet(make_app, client_for):
    page = client_for(make_app()).get("/admin").text

    assert "Copies of the database" in page
    assert "No copy yet." in page


def test_the_desk_shows_the_newest_copy(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK)

    page = client.get("/admin").text

    assert "The newest copy is from Monday, March 1, 2027." in page
    assert "The app keeps 1 copy." in page
    assert "The last copy failed." not in page


# ---------- By hand ----------


@pytest.fixture
def by_hand(tmp_path, monkeypatch):
    """Point the command at a small database in a temp folder. Return the folder of the copies."""
    source = make_database(tmp_path / "live.db", "Devou")
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{source.as_posix()}")
    monkeypatch.setenv("BACKUP_DIR", (tmp_path / "copies").as_posix())
    monkeypatch.setenv("EDIT_AUTH", "local")
    return tmp_path / "copies"


def test_the_command_copies_the_database(by_hand, capsys):
    assert backup.main([]) == 0

    (copy,) = list_copies(by_hand)
    assert names_in(copy.path) == ["Devou"]
    assert "Copied the database" in capsys.readouterr().out


def test_the_command_takes_a_name_for_the_copy(by_hand):
    assert backup.main(["before-0003"]) == 0

    assert names_in(by_hand / "ruck-before-0003.db") == ["Devou"]


@pytest.mark.parametrize("name", ["../escape", "Before", "a b", ""])
def test_the_command_refuses_a_bad_name(by_hand, name):
    assert backup.main([name]) == 1
    assert not by_hand.exists()


def test_the_backup_folder_comes_from_the_environment(by_hand):
    from app.config import load_settings

    assert load_settings().backup_dir == by_hand.as_posix()


def test_no_address_on_the_site_serves_a_copy(make_app, client_for):
    app = make_app()
    client = client_for(app)
    client.post("/admin/rucks/new", data=RUCK)

    for address in ("/backups/ruck-2027-03-01.db", "/static/ruck-2027-03-01.db", "/admin/backups/ruck-2027-03-01.db"):
        assert client.get(address).status_code == 404


# ---------- The map pictures ----------

PICTURE = "0123456789abcdef0123456789abcdef"


def map_folder(tmp_path):
    """A map folder like the one of the app: the salt, two pictures of one map, and a tile."""
    folder = tmp_path / "tiles"
    (folder / "maps").mkdir(parents=True)
    (folder / "tiles" / "abcd1234" / "15" / "1").mkdir(parents=True)
    (folder / "salt").write_bytes(b"salt")
    (folder / "maps" / f"{PICTURE}.webp").write_bytes(b"large")
    (folder / "maps" / f"{PICTURE}-s.webp").write_bytes(b"small")
    (folder / "maps" / f"{PICTURE}.webp.1a2b3c4d.part").write_bytes(b"half")
    (folder / "tiles" / "abcd1234" / "15" / "1" / "2.png").write_bytes(b"tile")
    return folder


def files_in(folder) -> list[str]:
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


def test_the_copies_get_each_map_picture_and_the_salt(tmp_path):
    copies = tmp_path / "copies" / backup.MAP_COPIES

    assert backup.copy_new_maps(map_folder(tmp_path), copies) == 3
    assert files_in(copies) == [f"maps/{PICTURE}-s.webp", f"maps/{PICTURE}.webp", "salt"]
    assert (copies / "maps" / f"{PICTURE}.webp").read_bytes() == b"large"


def test_a_map_picture_is_copied_one_time(tmp_path):
    folder = map_folder(tmp_path)
    copies = tmp_path / "copies" / backup.MAP_COPIES
    backup.copy_new_maps(folder, copies)

    assert backup.copy_new_maps(folder, copies) == 0


def test_a_lost_map_folder_costs_no_copy(tmp_path):
    folder = map_folder(tmp_path)
    copies = tmp_path / "copies" / backup.MAP_COPIES
    backup.copy_new_maps(folder, copies)

    assert backup.copy_new_maps(tmp_path / "gone", copies) == 0
    assert len(files_in(copies)) == 3


def test_a_copy_of_the_database_brings_the_map_pictures(tmp_path):
    source = tmp_path / "live.db"
    sqlite3.connect(source).close()
    backups = Backups(source, tmp_path / "copies", maps=map_folder(tmp_path))

    backups.copy_now(date(2027, 1, 1))

    assert (tmp_path / "copies" / backup.MAP_COPIES / "maps" / f"{PICTURE}.webp").is_file()
