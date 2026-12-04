"""Real-PostgreSQL fixtures for API integration tests.

Sync tests: drive the app with `TestClient`, run direct DB checks with
`asyncio.run(...)` on the NullPool `db_engine` (no pytest-asyncio needed).
"""

import asyncio
import os
import threading
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

import blackbox
import pytest
import uvicorn
from api.main import create_app
from app import DEBIT_RULE, SAFE_FIELDS
from blackbox import config as sdk_config
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import make_engine, prepare_db, truncate_all

KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"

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


@pytest.fixture
def collector_url(
    db_engine: AsyncEngine, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """Real API served by uvicorn in a background thread on a free port."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
    config = uvicorn.Config(
        create_app(clock=FixedClock()), host="127.0.0.1", port=0, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):  # up to 10 s for startup (lifespan + bootstrap)
        if server.started or not thread.is_alive():
            break
        thread.join(0.05)
    assert server.started, "uvicorn did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def sdk(collector_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after the test
    # Long interval: only the explicit flush delivers, so the test is deterministic.
    installed = blackbox.init(
        collector_url,
        KEY,
        safe_fields=SAFE_FIELDS,
        flush_interval_s=60,
        invariants=[DEBIT_RULE],  # as the demo registers it in create_app_from_env
    )
    try:
        yield installed
    finally:
        assert installed.sender is not None
        installed.sender.stop()


def rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.begin() as conn:
            return list((await conn.execute(text(sql))).all())

    return asyncio.run(q())
