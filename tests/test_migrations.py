"""Check that the migrations build the same tables as the models."""

from pathlib import Path

from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext

from app import models  # noqa: F401  Import the tables.
from app.db import Base, make_engine

ROOT = Path(__file__).parent.parent


def alembic_config(database_url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", database_url)
    return config


def test_migrations_match_the_models(tmp_path):
    database_url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    command.upgrade(alembic_config(database_url), "head")

    engine = make_engine(database_url)
    with engine.connect() as connection:
        differences = compare_metadata(MigrationContext.configure(connection), Base.metadata)
    engine.dispose()

    assert differences == []


def test_migrations_can_be_undone(tmp_path):
    database_url = f"sqlite:///{(tmp_path / 'migrated.db').as_posix()}"
    config = alembic_config(database_url)

    command.upgrade(config, "head")
    command.downgrade(config, "base")
