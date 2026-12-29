"""Shared test setup. Each test gets its own empty database in a temp folder."""

from __future__ import annotations

from dataclasses import replace
from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient

from app.config import EDIT_AUTH_ACCESS, EDIT_AUTH_LOCAL, Settings
from app.db import Base
from app.main import create_app
from app.models import KIND_SHOES, Gear, Ruck
from app.units import miles_to_meters


@pytest.fixture
def settings(tmp_path) -> Settings:
    """Settings for a PC with the edit pages open, like a dev machine."""
    database = (tmp_path / "test.db").as_posix()
    # An empty folder. A test that needs terrain writes its own file there.
    terrain = tmp_path / "terrain"
    terrain.mkdir()
    return Settings(
        database_url=f"sqlite:///{database}",
        edit_auth=EDIT_AUTH_LOCAL,
        terrain_dir=terrain.as_posix(),
        backup_dir=(tmp_path / "backups").as_posix(),
        photo_dir=(tmp_path / "photos").as_posix(),
        tile_dir=(tmp_path / "tiles").as_posix(),
    )


@pytest.fixture
def make_app(settings):
    """Return a function that builds the app with a fixed date for "today"."""
    apps = []

    def build(today: date = date(2027, 3, 1), *, edit_auth: str = EDIT_AUTH_LOCAL, access=None, **changes):
        app = create_app(replace(settings, edit_auth=edit_auth, **changes), today=lambda: today, access=access)
        Base.metadata.create_all(app.state.engine)
        apps.append(app)
        return app

    yield build

    for app in apps:
        app.state.engine.dispose()


@pytest.fixture
def locked_app(make_app):
    """The app as the internet sees it: the edit pages ask for sign-in."""
    return make_app(edit_auth=EDIT_AUTH_ACCESS)


@pytest.fixture
def add_ruck():
    """Return a function that saves one ruck. It returns the id of the ruck."""

    def add(app, day: date, miles: float, *, start: time = time(12, 0), **columns) -> int:
        with app.state.open_session() as session:
            ruck = Ruck(
                started_at=datetime.combine(day, start),
                local_date=day,
                distance_m=miles_to_meters(miles),
                **columns,
            )
            session.add(ruck)
            session.commit()
            return ruck.id

    return add


@pytest.fixture
def add_gear():
    """Return a function that saves one item of gear. It returns the id of the item."""

    def add(app, name: str = "Trail shoes", *, kind: str = KIND_SHOES, **columns) -> int:
        with app.state.open_session() as session:
            item = Gear(kind=kind, name=name, **columns)
            session.add(item)
            session.commit()
            return item.id

    return add


@pytest.fixture
def all_gear():
    """Return a function that reads each saved item of gear, oldest first."""

    def read(app) -> list[Gear]:
        with app.state.open_session() as session:
            return list(session.query(Gear).order_by(Gear.id))

    return read


@pytest.fixture
def client_for():
    def build(app) -> TestClient:
        return TestClient(app, follow_redirects=False)

    return build


@pytest.fixture
def all_rucks():
    """Return a function that reads each saved ruck, oldest first."""

    def read(app) -> list[Ruck]:
        with app.state.open_session() as session:
            return list(session.query(Ruck).order_by(Ruck.id))

    return read
