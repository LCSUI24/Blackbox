import asyncio
from typing import Any

from api.clock import SystemClock
from api.config import Settings
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine


def test_select_one(db_engine: AsyncEngine) -> None:
    async def q() -> int:
        async with db_engine.connect() as conn:
            return int((await conn.execute(text("SELECT 1"))).scalar_one())

    assert asyncio.run(q()) == 1


def test_app_gets_injected_clock(api_client: TestClient, clock: Any) -> None:
    app: Any = api_client.app
    assert app.state.clock is clock


def test_default_clock_is_utc() -> None:
    assert SystemClock().now().utcoffset() is not None


def test_bootstrap_key_masked() -> None:
    s = Settings(bootstrap_project_key="SEEDED-SECRET-1")  # type: ignore[arg-type]
    assert "SEEDED-SECRET-1" not in repr(s) and "SEEDED-SECRET-1" not in str(s)
    assert s.bootstrap_project_key is not None
    assert s.bootstrap_project_key.get_secret_value() == "SEEDED-SECRET-1"


def test_migration_matches_core_tables(db_engine: AsyncEngine) -> None:
    from api.tables import metadata
    from sqlalchemy import inspect

    def columns(sync_conn: Any) -> dict[str, set[str]]:
        insp = inspect(sync_conn)
        return {t: {c["name"] for c in insp.get_columns(t)} for t in metadata.tables}

    async def q() -> dict[str, set[str]]:
        async with db_engine.connect() as conn:
            return await conn.run_sync(columns)

    db_cols = asyncio.run(q())
    assert db_cols == {n: set(t.columns.keys()) for n, t in metadata.tables.items()}
