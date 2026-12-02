"""Real-PostgreSQL fixtures for API integration tests.

Sync tests: drive the app with `TestClient`, run direct DB checks with
`asyncio.run(...)` on the NullPool `db_engine` (no pytest-asyncio needed).
"""

import asyncio
import os
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import make_engine, prepare_db, truncate_all

# Disposable credential of the local throwaway container (port 55432), not a secret.
DEFAULT_TEST_DB_URL = (
    "postgresql+asyncpg://blackbox:blackbox_test@localhost:55432/blackbox_test"
)
FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


class FixedClock:
    def __init__(self, now: datetime = FIXED_NOW) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current

    def advance(self, delta: timedelta) -> None:
        self.current += delta


@pytest.fixture(scope="session")
def db_url() -> str:
    return prepare_db(os.environ.get("BLACKBOX_TEST_DATABASE_URL", DEFAULT_TEST_DB_URL))


@pytest.fixture
def db_engine(db_url: str) -> Iterator[AsyncEngine]:
    engine = make_engine(db_url)
    asyncio.run(truncate_all(engine))
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def api_client(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)  # read by api.config.Settings
    with TestClient(create_app(clock=clock)) as client:
        yield client
