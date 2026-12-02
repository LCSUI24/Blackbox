"""Retention purge (R13.9): traces idle for more than 7 days are hard-deleted."""

import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta

import api.retention
import pytest
from api.main import create_app
from api.retention import purge_expired
from api.tables import events, incidents, projects, traces
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests.integration.conftest import FIXED_NOW, FixedClock

PROJECT = uuid.UUID("00000000-0000-0000-0000-0000000000a1")
OLD = uuid.UUID("00000000-0000-0000-0000-0000000000b1")  # 7 days + 1 s
EDGE = uuid.UUID("00000000-0000-0000-0000-0000000000b2")  # exactly 7 days
FRESH = uuid.UUID("00000000-0000-0000-0000-0000000000b3")  # 6 days
DAY = timedelta(days=1)


async def _seed(engine: AsyncEngine, ages: dict[uuid.UUID, timedelta]) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            insert(projects).values(id=PROJECT, name="retention", key_hash="h-ret")
        )
        for n, (trace_id, age) in enumerate(ages.items(), start=1):
            at = FIXED_NOW - age
            await conn.execute(
                insert(traces).values(
                    project_id=PROJECT, id=trace_id, last_received_at=at
                )
            )
            await conn.execute(
                insert(events).values(
                    project_id=PROJECT,
                    event_id=uuid.UUID(int=0xE00 + n),
                    trace_id=trace_id,
                    sequence=1,
                    type="request_start",
                    operation="request",
                    recorded_at=at,
                    received_at=at,
                )
            )
            await conn.execute(
                insert(incidents).values(
                    project_id=PROJECT,
                    trace_id=trace_id,
                    trigger="http_5xx",
                    opened_at=at,
                    last_seen_at=at,
                )
            )


async def _remaining(engine: AsyncEngine) -> dict[str, set[uuid.UUID]]:
    async with engine.connect() as conn:
        return {
            t.name: set((await conn.execute(select(col))).scalars())
            for t, col in (
                (traces, traces.c.id),
                (events, events.c.trace_id),
                (incidents, incidents.c.trace_id),
            )
        }


async def _purge(engine: AsyncEngine) -> int:
    async with async_sessionmaker(engine)() as session:
        return await purge_expired(session, FIXED_NOW)


def _wait_for(cond: Callable[[], bool], timeout: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return cond()


def test_retention_purge(db_engine: AsyncEngine) -> None:
    asyncio.run(_seed(db_engine, {OLD: 7 * DAY + timedelta(seconds=1), FRESH: 6 * DAY}))

    assert asyncio.run(_purge(db_engine)) == 1

    left = asyncio.run(_remaining(db_engine))
    assert left == {"traces": {FRESH}, "events": {FRESH}, "incidents": {FRESH}}


def test_exactly_seven_days_stays(db_engine: AsyncEngine) -> None:
    asyncio.run(_seed(db_engine, {EDGE: 7 * DAY}))

    assert asyncio.run(_purge(db_engine)) == 0
    assert asyncio.run(_remaining(db_engine))["traces"] == {EDGE}


def test_purge_log_carries_only_the_count(
    db_engine: AsyncEngine, caplog: pytest.LogCaptureFixture
) -> None:
    asyncio.run(_seed(db_engine, {OLD: 8 * DAY}))
    with caplog.at_level(logging.INFO, logger="api.retention"):
        asyncio.run(_purge(db_engine))

    assert [r.getMessage() for r in caplog.records] == ["retention purged 1 traces"]
    assert str(OLD) not in caplog.text and str(PROJECT) not in caplog.text


def _trace_count(engine: AsyncEngine) -> int:
    async def go() -> int:
        async with engine.connect() as conn:
            return (
                await conn.execute(select(func.count()).select_from(traces))
            ).scalar_one()

    return asyncio.run(go())


def test_lifespan_purges_at_startup_with_injected_clock(
    db_engine: AsyncEngine, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    asyncio.run(_seed(db_engine, {OLD: 7 * DAY + timedelta(seconds=1), FRESH: 6 * DAY}))
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_RETENTION_ENABLED", "true")

    # FIXED_NOW is in the past relative to the wall clock: only the injected
    # clock makes FRESH survive, so this proves the lifespan uses it.
    with TestClient(create_app(clock=FixedClock())):
        assert _wait_for(lambda: _trace_count(db_engine) == 1)
        assert asyncio.run(_remaining(db_engine))["traces"] == {FRESH}


def test_lifespan_loop_survives_a_failed_iteration(
    db_engine: AsyncEngine, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_RETENTION_ENABLED", "true")
    monkeypatch.setenv("BLACKBOX_RETENTION_INTERVAL_S", "0.05")
    calls: list[int] = []
    real = api.retention.purge_expired

    async def flaky(session: AsyncSession, now: datetime) -> int:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("boom")
        return await real(session, now)

    monkeypatch.setattr(api.retention, "purge_expired", flaky)
    asyncio.run(_seed(db_engine, {OLD: 8 * DAY}))

    with TestClient(create_app(clock=FixedClock())):
        assert _wait_for(lambda: len(calls) >= 2 and _trace_count(db_engine) == 0)
