"""Copies of the database, of the photos and of the map pictures.

The app copies the database after each change to a ruck. A copy is a whole
SQLite file, named for the day: ruck-2027-01-01.db. A later copy on the same
day replaces it. A day with no change has no copy.

- The app keeps the copies of the newest KEEP_DAILY days.
- The app keeps the first copy of each month for always.

The photos go in photos/ in the same folder. A photo file never changes, so
one copy of each is enough.

- The app copies each new photo. A photo that is missing on the site stays in the copies.
- A photo that the app deleted moves to photos-removed/. It stays there for KEEP_DAILY days.

The map pictures go in maps/ in the same folder. A map picture never changes, so
one copy of each is enough. The copies leave out the tiles. The app can get a tile again.

Copy the database, the photos and the map pictures by hand:

    python -m app.backup

Give the copy of the database a name to keep it for always, like before a database change:

    python -m app.backup before-0003
"""

from __future__ import annotations

import logging
import re
import shutil
import sqlite3
import sys
import threading
import time
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import load_settings
from app.photos import FILE_NAME, large_file, small_file
from app.tiles import MAP_NAME

log = logging.getLogger("ruck.backup")

# Keep the copies of this many days.
KEEP_DAILY = 30
# A copy that the app made: ruck-2027-01-01.db.
DATED_COPY = re.compile(r"ruck-(\d{4}-\d{2}-\d{2})\.db")
# A name that a person gave a copy: small letters, digits and hyphens.
GIVEN_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")
# The folder for the copies of the photos, inside the backup folder.
PHOTO_COPIES = "photos"
# The folder for the copies of the photos that the app deleted.
REMOVED_PHOTOS = "photos-removed"
# The folder for the copies of the map pictures. It has the same layout as the map folder of the app.
MAP_COPIES = "maps"
SECONDS_IN_DAY = 86400


class BackupFailed(RuntimeError):
    """The copy is not a good database."""


def database_file(database_url: str) -> Path | None:
    """The file of a SQLite database. None for a database that has no file."""
    url = make_url(database_url)
    if not url.drivername.startswith("sqlite") or not url.database or url.database == ":memory:":
        return None
    return Path(url.database)


def copy_database(source: Path, target: Path) -> None:
    """Copy a SQLite database while the app uses it. Check the copy before it gets its name."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.unlink(missing_ok=True)
    try:
        with closing(sqlite3.connect(source, timeout=5)) as live, closing(sqlite3.connect(part)) as copy:
            live.backup(copy)
            (verdict,) = copy.execute("PRAGMA integrity_check").fetchone()
        if verdict != "ok":
            raise BackupFailed(f"The copy failed its check: {verdict}")
        # The old copy stays until the new one is whole.
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


@dataclass(frozen=True)
class Copy:
    path: Path
    day: date


def list_copies(folder: Path) -> list[Copy]:
    """The dated copies in a folder, the newest first."""
    copies = []
    if folder.is_dir():
        for path in folder.iterdir():
            match = DATED_COPY.fullmatch(path.name)
            if match is None:
                continue
            try:
                copies.append(Copy(path, date.fromisoformat(match[1])))
            except ValueError:
                continue
    return sorted(copies, key=lambda copy: copy.day, reverse=True)


def prune(folder: Path, keep_daily: int = KEEP_DAILY) -> list[Path]:
    """Delete the old copies. Keep the newest ones, and the first copy of each month."""
    copies = list_copies(folder)

    first_of_month: dict[tuple[int, int], Path] = {}
    for copy in copies:
        # The list is newest first. The last copy seen for a month is its first one.
        first_of_month[(copy.day.year, copy.day.month)] = copy.path
    keep = {copy.path for copy in copies[:keep_daily]} | set(first_of_month.values())

    removed = []
    for copy in copies:
        if copy.path not in keep:
            copy.path.unlink()
            removed.append(copy.path)
    return removed


def copy_file(source: Path, target: Path) -> None:
    """Copy one file. The target gets its name only when the copy is whole."""
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    try:
        shutil.copyfile(source, part)
        part.replace(target)
    finally:
        part.unlink(missing_ok=True)


def copy_new_photos(source: Path, copies: Path) -> int:
    """Copy each photo file that the copies do not have. Return how many.

    This deletes nothing. A photo folder that is empty by mistake costs no copy.
    """
    if not source.is_dir():
        return 0
    have = {path.name for path in copies.iterdir()} if copies.is_dir() else set()
    copied = 0
    for path in source.iterdir():
        if path.name not in have and FILE_NAME.fullmatch(path.name):
            copy_file(path, copies / path.name)
            copied += 1
    return copied


def copy_new_maps(source: Path, copies: Path) -> int:
    """Copy each map picture that the copies do not have. Return how many files.

    Copy the salt too. The name of each picture comes from it.
    This deletes nothing. It leaves out the tiles: the app can get a tile again.
    """
    pictures = source / "maps"
    if not pictures.is_dir():
        return 0
    have = {path.name for path in (copies / "maps").iterdir()} if (copies / "maps").is_dir() else set()
    copied = 0
    for path in pictures.iterdir():
        if path.name not in have and MAP_NAME.fullmatch(path.name):
            copy_file(path, copies / "maps" / path.name)
            copied += 1

    salt = source / "salt"
    if salt.is_file() and not (copies / "salt").exists():
        copy_file(salt, copies / "salt")
        copied += 1
    return copied


def set_aside_photos(names: Iterable[str], copies: Path, removed: Path) -> None:
    """Move the copies of each deleted photo to the folder for removed photos."""
    for name in names:
        for file_name in (large_file(name), small_file(name)):
            path = copies / file_name
            if FILE_NAME.fullmatch(file_name) and path.is_file():
                # A new file, so its time is the time of the move.
                copy_file(path, removed / file_name)
                path.unlink()


def drop_old_removed_photos(removed: Path, now: float, keep_days: int = KEEP_DAILY) -> list[Path]:
    """Delete each removed photo that is older than keep_days."""
    dropped = []
    if removed.is_dir():
        for path in removed.iterdir():
            if FILE_NAME.fullmatch(path.name) and now - path.stat().st_mtime > keep_days * SECONDS_IN_DAY:
                path.unlink()
                dropped.append(path)
    return dropped


def count_photos(copies: Path) -> int:
    """How many photos the copies hold. Each photo is two files."""
    if not copies.is_dir():
        return 0
    return sum(1 for path in copies.iterdir() if FILE_NAME.fullmatch(path.name) and not path.name.endswith("-s.jpg"))


@dataclass(frozen=True)
class BackupStatus:
    """What the desk shows about the copies."""

    # The day of the newest copy. None when there is no copy.
    newest: date | None
    count: int
    # True when the last try to copy failed.
    failed: bool
    # How many photos the copies hold.
    photos: int = 0


class Backups:
    """Makes the copies for one database, one photo folder and one map folder. One copy at a time."""

    def __init__(
        self, source: Path | None, folder: Path, photos: Path | None = None, maps: Path | None = None
    ) -> None:
        self.source = source
        self.folder = folder
        self.photos = photos
        self.maps = maps
        self.failed = False
        self._lock = threading.Lock()

    def copy_now(self, day: date, name: str | None = None, removed_photos: Iterable[str] = ()) -> Path | None:
        """Copy the database, the photos and the map pictures. Return the copy, or None when there is no database file yet."""
        if self.source is None or not self.source.is_file():
            return None

        target = self.folder / f"ruck-{name or day.isoformat()}.db"
        with self._lock:
            copy_database(self.source, target)
            prune(self.folder)
            self.copy_photos(removed_photos)
            self.copy_maps()
        return target

    def copy_photos(self, removed_photos: Iterable[str] = ()) -> None:
        """Bring the copies of the photos up to date."""
        if self.photos is None:
            return
        copies = self.folder / PHOTO_COPIES
        removed = self.folder / REMOVED_PHOTOS
        set_aside_photos(removed_photos, copies, removed)
        copy_new_photos(self.photos, copies)
        drop_old_removed_photos(removed, time.time())

    def copy_maps(self) -> None:
        """Bring the copies of the map pictures up to date."""
        if self.maps is not None:
            copy_new_maps(self.maps, self.folder / MAP_COPIES)

    def after_change(self, day: date, removed_photos: Iterable[str] = ()) -> None:
        """Copy the database and the photos after a ruck changed. A failed copy must not fail the change."""
        try:
            self.copy_now(day, removed_photos=removed_photos)
            self.failed = False
        except (OSError, sqlite3.Error, BackupFailed):
            self.failed = True
            log.exception("The copy of the database failed.")

    def status(self) -> BackupStatus:
        try:
            copies = list_copies(self.folder)
            photos = count_photos(self.folder / PHOTO_COPIES)
        except OSError:
            return BackupStatus(None, 0, True)
        return BackupStatus(copies[0].day if copies else None, len(copies), self.failed, photos)


def main(names: list[str]) -> int:
    name = names[0] if names else None
    if name is not None and not GIVEN_NAME.fullmatch(name):
        print("Give a name with small letters, digits and hyphens, like before-0003.")
        return 1

    settings = load_settings()
    backups = Backups(
        database_file(settings.database_url), Path(settings.backup_dir), Path(settings.photo_dir), Path(settings.tile_dir)
    )
    copy = backups.copy_now(datetime.now(settings.tz).date(), name)
    print("There is no database file yet." if copy is None else f"Copied the database to {copy}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
