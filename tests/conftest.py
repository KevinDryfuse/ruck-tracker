"""Shared test setup. Each test gets its own empty database in a temp folder."""

from __future__ import annotations

from datetime import date, datetime, time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Base
from app.main import create_app
from app.models import Ruck
from app.units import miles_to_meters


@pytest.fixture
def settings(tmp_path) -> Settings:
    database = (tmp_path / "test.db").as_posix()
    return Settings(database_url=f"sqlite:///{database}")


@pytest.fixture
def make_app(settings):
    """Return a function that builds the app with a fixed date for "today"."""
    apps = []

    def build(today: date = date(2027, 3, 1)):
        app = create_app(settings, today=lambda: today)
        Base.metadata.create_all(app.state.engine)
        apps.append(app)
        return app

    yield build

    for app in apps:
        app.state.engine.dispose()


@pytest.fixture
def add_ruck():
    """Return a function that saves one ruck of the given miles on the given day."""

    def add(app, day: date, miles: float) -> None:
        with app.state.open_session() as session:
            session.add(
                Ruck(
                    started_at=datetime.combine(day, time(12, 0)),
                    local_date=day,
                    distance_m=miles_to_meters(miles),
                )
            )
            session.commit()

    return add


@pytest.fixture
def client_for():
    def build(app) -> TestClient:
        return TestClient(app)

    return build
