"""Copies of the database.

The app copies the database after each change to a ruck. A copy is a whole
SQLite file, named for the day: ruck-2027-01-01.db. A later copy on the same
day replaces it. A day with no change has no copy.

- The app keeps the copies of the newest KEEP_DAILY days.
- The app keeps the first copy of each month for always.

Copy the database by hand:

    python -m app.backup

Give the copy a name to keep it for always, like before a database change:

    python -m app.backup before-0003
"""

from __future__ import annotations

import logging
import re
import sqlite3
import sys
import threading
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.engine import make_url

from app.config import load_settings

log = logging.getLogger("ruck.backup")

# Keep the copies of this many days.
KEEP_DAILY = 30
# A copy that the app made: ruck-2027-01-01.db.
DATED_COPY = re.compile(r"ruck-(\d{4}-\d{2}-\d{2})\.db")
# A name that a person gave a copy: small letters, digits and hyphens.
GIVEN_NAME = re.compile(r"[a-z0-9][a-z0-9-]*")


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


@dataclass(frozen=True)
class BackupStatus:
    """What the desk shows about the copies."""

    # The day of the newest copy. None when there is no copy.
    newest: date | None
    count: int
    # True when the last try to copy failed.
    failed: bool


class Backups:
    """Makes the copies for one database. One copy at a time."""

    def __init__(self, source: Path | None, folder: Path) -> None:
        self.source = source
        self.folder = folder
        self.failed = False
        self._lock = threading.Lock()

    def copy_now(self, day: date, name: str | None = None) -> Path | None:
        """Copy the database. Return the copy, or None when there is no database file yet."""
        if self.source is None or not self.source.is_file():
            return None

        target = self.folder / f"ruck-{name or day.isoformat()}.db"
        with self._lock:
            copy_database(self.source, target)
            prune(self.folder)
        return target

    def after_change(self, day: date) -> None:
        """Copy the database after a ruck changed. A failed copy must not fail the change."""
        try:
            self.copy_now(day)
            self.failed = False
        except (OSError, sqlite3.Error, BackupFailed):
            self.failed = True
            log.exception("The copy of the database failed.")

    def status(self) -> BackupStatus:
        try:
            copies = list_copies(self.folder)
        except OSError:
            return BackupStatus(None, 0, True)
        return BackupStatus(copies[0].day if copies else None, len(copies), self.failed)


def main(names: list[str]) -> int:
    name = names[0] if names else None
    if name is not None and not GIVEN_NAME.fullmatch(name):
        print("Give a name with small letters, digits and hyphens, like before-0003.")
        return 1

    settings = load_settings()
    backups = Backups(database_file(settings.database_url), Path(settings.backup_dir))
    copy = backups.copy_now(datetime.now(settings.tz).date(), name)
    print("There is no database file yet." if copy is None else f"Copied the database to {copy}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
