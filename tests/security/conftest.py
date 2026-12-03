"""Real-PostgreSQL fixtures for security tests (leakage, cross-project isolation).

Sync tests: drive the app with `TestClient`, run direct DB checks with
`asyncio.run(...)` on the NullPool `sec_engine` (no pytest-asyncio needed).
"""

import asyncio
import os
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import make_engine, prepare_db, truncate_all

# Own database so security runs don't clash with integration/property runs.
# Disposable credential of the local throwaway container (port 55432), not a secret.
DEFAULT_SEC_DB_URL = (
    "postgresql+asyncpg://blackbox:blackbox_test@localhost:55432/blackbox_test_sec"
)
FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
KEY_A = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY_A = "bbr_test_0000000000000000000000000000000000000000000"


class FixedClock:
    def __init__(self, now: datetime = FIXED_NOW) -> None:
        self.current = now

    def now(self) -> datetime:
        return self.current


def rows(engine: AsyncEngine, sql: str, **params: Any) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.begin() as conn:
            return list((await conn.execute(text(sql), params)).all())

    return asyncio.run(q())


def add_project(engine: AsyncEngine, project_id: UUID, key: str) -> None:
    """Insert a second project directly (no public creation endpoint exists)."""

    async def q() -> None:
        async with engine.begin() as conn:
            await conn.execute(
                text("INSERT INTO projects (id, name, key_hash) VALUES (:id, :n, :h)"),
                {"id": project_id, "n": f"project-{project_id}", "h": hash_key(key)},
            )

    asyncio.run(q())


@pytest.fixture(scope="session")
def sec_url() -> str:
    url = os.environ.get("BLACKBOX_TEST_SEC_DATABASE_URL")
    if not url and os.environ.get("CI") == "true":
        url = os.environ.get("BLACKBOX_TEST_DATABASE_URL")
    return prepare_db(url or DEFAULT_SEC_DB_URL)


@pytest.fixture
def sec_engine(sec_url: str) -> Iterator[AsyncEngine]:
    engine = make_engine(sec_url)
    asyncio.run(truncate_all(engine))
    yield engine
    asyncio.run(engine.dispose())


@pytest.fixture
def sec_client(
    sec_engine: AsyncEngine, sec_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    """Real app on real PostgreSQL with project A bootstrapped from `KEY_A` and
    `READ_KEY_A`."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", sec_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "project-a")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY_A)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY_A)
    monkeypatch.setenv("BLACKBOX_RETENTION_ENABLED", "false")
    with TestClient(create_app(clock=FixedClock())) as client:
        yield client
