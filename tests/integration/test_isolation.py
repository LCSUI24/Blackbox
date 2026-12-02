"""CP-8 Project Isolation, database level (R13.4, R13.5, R16.2).

**Validates: Requirements 13.4, 13.5, 16.2**
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from api.tables import events, incidents, projects, traces
from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "services" / "api" / "alembic.ini"
FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)

PROJECT_A = uuid.UUID("00000000-0000-0000-0000-00000000000a")
PROJECT_B = uuid.UUID("00000000-0000-0000-0000-00000000000b")
TRACE_A = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
EVENT_A = uuid.UUID("00000000-0000-0000-0000-0000000000e1")
EVENT_B = uuid.UUID("00000000-0000-0000-0000-0000000000e2")


def _run(engine: AsyncEngine, fn: Callable[[AsyncConnection], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        async with engine.begin() as conn:
            return await fn(conn)

    return asyncio.run(go())


async def _seed(conn: AsyncConnection) -> None:
    await conn.execute(
        projects.insert(),
        [
            {"id": PROJECT_A, "name": "a", "key_hash": "hash-a"},
            {"id": PROJECT_B, "name": "b", "key_hash": "hash-b"},
        ],
    )
    await conn.execute(
        traces.insert().values(
            project_id=PROJECT_A, id=TRACE_A, last_received_at=FIXED_NOW
        )
    )


def _event(project_id: uuid.UUID, event_id: uuid.UUID) -> dict[str, Any]:
    return {
        "project_id": project_id,
        "event_id": event_id,
        "trace_id": TRACE_A,
        "sequence": 1,
        "type": "request_start",
        "operation": "POST /checkout",
        "recorded_at": FIXED_NOW,
        "received_at": FIXED_NOW,
    }


def test_cross_project_fk_rejected(db_engine: AsyncEngine) -> None:
    _run(db_engine, _seed)

    async def attach_b_to_a(conn: AsyncConnection) -> None:
        await conn.execute(events.insert().values(**_event(PROJECT_B, EVENT_B)))

    with pytest.raises(IntegrityError, match="events_project_id_trace_id_fkey"):
        _run(db_engine, attach_b_to_a)

    async def attach_incident(conn: AsyncConnection) -> None:
        await conn.execute(
            incidents.insert().values(
                project_id=PROJECT_B,
                trace_id=TRACE_A,
                trigger="http_5xx",
                opened_at=FIXED_NOW,
                last_seen_at=FIXED_NOW,
            )
        )

    with pytest.raises(IntegrityError, match="incidents_project_id_trace_id_fkey"):
        _run(db_engine, attach_incident)

    async def counts(conn: AsyncConnection) -> tuple[int, int]:
        n_events = await conn.execute(select(func.count()).select_from(events))
        n_inc = await conn.execute(select(func.count()).select_from(incidents))
        return int(n_events.scalar_one()), int(n_inc.scalar_one())

    assert _run(db_engine, counts) == (0, 0)


def test_same_trace_uuid_in_two_projects_rejected(db_engine: AsyncEngine) -> None:
    _run(db_engine, _seed)

    async def reuse_trace(conn: AsyncConnection) -> None:
        await conn.execute(
            traces.insert().values(
                project_id=PROJECT_B, id=TRACE_A, last_received_at=FIXED_NOW
            )
        )

    with pytest.raises(IntegrityError, match="uq_traces_id"):
        _run(db_engine, reuse_trace)

    async def owner(conn: AsyncConnection) -> list[Any]:
        rows = await conn.execute(select(traces.c.project_id))
        return list(rows.scalars())

    assert _run(db_engine, owner) == [PROJECT_A]


def test_delete_project_cascades(db_engine: AsyncEngine) -> None:
    async def seed_full(conn: AsyncConnection) -> None:
        await _seed(conn)
        await conn.execute(events.insert().values(**_event(PROJECT_A, EVENT_A)))
        await conn.execute(
            incidents.insert().values(
                project_id=PROJECT_A,
                trace_id=TRACE_A,
                trigger="exception",
                opened_at=FIXED_NOW,
                last_seen_at=FIXED_NOW,
            )
        )

    _run(db_engine, seed_full)

    async def delete_and_count(conn: AsyncConnection) -> list[int]:
        await conn.execute(projects.delete().where(projects.c.id == PROJECT_A))
        return [
            int((await conn.execute(select(func.count()).select_from(t))).scalar_one())
            for t in (traces, events, incidents)
        ]

    assert _run(db_engine, delete_and_count) == [0, 0, 0]


def test_upgrade_and_downgrade_run_cleanly(db_engine: AsyncEngine, db_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)

    async def table_names(conn: AsyncConnection) -> set[str]:
        rows = await conn.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        )
        return set(rows.scalars()) - {"alembic_version"}

    expected = {"projects", "traces", "events", "incidents"}
    try:
        command.downgrade(cfg, "base")
        assert _run(db_engine, table_names) == set()
    finally:
        command.upgrade(cfg, "head")  # leave the DB at head for other tests
    assert _run(db_engine, table_names) >= expected
