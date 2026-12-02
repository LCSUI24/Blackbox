"""PostgreSQL fixtures for property tests.

Hypothesis reuses function-scoped fixtures across examples, so tests call
``truncate_all(pg_engine)`` inside the test body once per example.
"""

import asyncio
import os
from collections.abc import Iterator

import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import make_engine, prepare_db

# Own database so property runs don't clash with integration runs on blackbox_test.
DEFAULT_PROP_DB_URL = (
    "postgresql+asyncpg://blackbox:blackbox_test@localhost:55432/blackbox_test_prop"
)


@pytest.fixture(scope="session")
def pg_url() -> str:
    url = os.environ.get("BLACKBOX_TEST_PROP_DATABASE_URL")
    if not url and os.environ.get("CI") == "true":
        url = os.environ.get("BLACKBOX_TEST_DATABASE_URL")
    return prepare_db(url or DEFAULT_PROP_DB_URL)


@pytest.fixture(scope="session")
def pg_engine(pg_url: str) -> Iterator[AsyncEngine]:
    engine = make_engine(pg_url)  # NullPool: safe across per-example asyncio.run()
    yield engine
    asyncio.run(engine.dispose())
