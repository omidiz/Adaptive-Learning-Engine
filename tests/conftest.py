import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import text

# Tests empty every table, so they only ever use a database of their own.
os.environ["ALE_DATABASE_URL"] = os.environ.get(
    "ALE_TEST_DATABASE_URL", "postgresql+psycopg://ale:ale@localhost:5432/ale_test"
)

from ale.api.app import app
from ale.api.deps import get_now
from ale.config import Settings, get_settings
from ale.db.models import Base
from ale.db.session import session_factory

ROOT = Path(__file__).parent.parent


@pytest.fixture(scope="session")
def alembic_config() -> Config:
    return Config(ROOT / "alembic.ini")


@pytest.fixture(scope="session")
def migrated(alembic_config: Config) -> None:
    command.upgrade(alembic_config, "head")


@pytest.fixture
def session(migrated):
    with session_factory().begin() as session:
        yield session


@pytest.fixture
def clean_db(migrated) -> None:
    tables = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with session_factory().begin() as session:
        session.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 1, 1, 9, tzinfo=UTC)

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def settings() -> Settings:
    return Settings(_env_file=None)


@pytest.fixture
def client(clean_db, clock, settings):
    app.dependency_overrides[get_now] = lambda: clock.now
    app.dependency_overrides[get_settings] = lambda: settings
    yield TestClient(app)
    app.dependency_overrides.clear()
