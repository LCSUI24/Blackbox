"""Migration 0002_read_keys (incident-explorer R1.1).

**Validates: Requirements 1.1**
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests._db import truncate_all

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "services" / "api" / "alembic.ini"
REV_0001 = "0001_initial_capture_ingestion"


def _run(engine: AsyncEngine, fn: Callable[[AsyncConnection], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        async with engine.begin() as conn:
            return await fn(conn)

    return asyncio.run(go())


@pytest.fixture
def alembic_cfg(db_engine: AsyncEngine, db_url: str) -> Iterator[Config]:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    yield cfg
    command.upgrade(cfg, "head")  # leave the DB at head for other tests
    asyncio.run(truncate_all(db_engine))


async def _schema(conn: AsyncConnection) -> dict[str, Any]:
    cols = await conn.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_name = 'projects'"
        )
    )
    cons = await conn.execute(
        text(
            "SELECT conname, contype::text, pg_get_constraintdef(oid) "
            "FROM pg_constraint "
            "WHERE conrelid = 'projects'::regclass"
        )
    )
    idx = await conn.execute(
        text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
    )
    return {
        "columns": {r[0]: r[1:] for r in cols},
        "constraints": {r[0]: r[1:] for r in cons},
        "indexes": {r[0]: r[1] for r in idx},
    }


def test_head_has_columns_constraints_and_indexes(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    s = _run(db_engine, _schema)
    assert s["columns"]["read_key_hash"][:2] == ("text", "YES")
    data_type, nullable, default = s["columns"]["is_demo"]
    assert (data_type, nullable, default) == ("boolean", "NO", "false")
    assert s["constraints"]["uq_projects_read_key_hash"][0] == "u"
    kind, check = s["constraints"]["ck_projects_keys_differ"]
    assert kind == "c" and "IS DISTINCT FROM" in check
    incidents_idx = s["indexes"]["idx_incidents_list"]
    traces_idx = s["indexes"]["idx_traces_list"]
    assert "(project_id, opened_at DESC, id DESC)" in incidents_idx
    assert "(project_id, last_received_at DESC, id DESC)" in traces_idx


def test_existing_rows_get_is_demo_false(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    command.downgrade(alembic_cfg, REV_0001)

    async def insert_old(conn: AsyncConnection) -> None:
        await conn.execute(
            text("INSERT INTO projects (name, key_hash) VALUES ('old', 'hash-old')")
        )

    _run(db_engine, insert_old)
    command.upgrade(alembic_cfg, "head")

    async def read(conn: AsyncConnection) -> list[Any]:
        rows = await conn.execute(text("SELECT is_demo, read_key_hash FROM projects"))
        return [tuple(r) for r in rows]

    assert _run(db_engine, read) == [(False, None)]


def test_equal_key_and_read_key_hash_rejected(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    async def insert_equal(conn: AsyncConnection) -> None:
        await conn.execute(
            text(
                "INSERT INTO projects (name, key_hash, read_key_hash) "
                "VALUES ('p', 'same', 'same')"
            )
        )

    with pytest.raises(IntegrityError, match="ck_projects_keys_differ"):
        _run(db_engine, insert_equal)


def test_downgrade_to_0001_and_upgrade_again(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    command.downgrade(alembic_cfg, REV_0001)
    s = _run(db_engine, _schema)
    assert {"read_key_hash", "is_demo"}.isdisjoint(s["columns"])
    assert {"uq_projects_read_key_hash", "ck_projects_keys_differ"}.isdisjoint(
        s["constraints"]
    )
    assert {"idx_incidents_list", "idx_traces_list"}.isdisjoint(s["indexes"])

    command.upgrade(alembic_cfg, "head")
    s = _run(db_engine, _schema)
    assert {"read_key_hash", "is_demo"} <= s["columns"].keys()
    assert {"idx_incidents_list", "idx_traces_list"} <= s["indexes"].keys()
