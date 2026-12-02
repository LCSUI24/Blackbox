"""Project isolation property test against real PostgreSQL."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from api.errors import ApiError
from api.ingestion import ingest
from api.schemas.events import EventBatch
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests._db import truncate_all

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PROJECTS = [
    UUID("00000000-0000-0000-0000-0000000000a1"),
    UUID("00000000-0000-0000-0000-0000000000b2"),
]
TRACES = [UUID(int=0x100 + i) for i in range(4)]
# Shared pool: both projects may reuse an event_id, and parents may point at the
# other project's events.
EVENT_IDS = [UUID(int=0x200 + i) for i in range(6)]

_event = st.fixed_dictionaries(
    {
        "event_id": st.sampled_from(EVENT_IDS),
        "trace_id": st.sampled_from(TRACES),
        "sequence": st.integers(1, 5),
        "parent_event_id": st.none() | st.sampled_from(EVENT_IDS),
        "amount": st.integers(0, 1000),
    }
)
_ops = st.lists(
    st.tuples(st.integers(0, 1), st.lists(_event, min_size=1, max_size=4)),
    min_size=1,
    max_size=8,
)

Snapshot = dict[str, list[tuple[Any, ...]]]


def _wire(ev: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(ev["event_id"]),
        "trace_id": str(ev["trace_id"]),
        "sequence": ev["sequence"],
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": "domain_event",
        "operation": "checkout",
        "safe_payload": {"amount": ev["amount"]},
        "parent_event_id": (
            None if ev["parent_event_id"] is None else str(ev["parent_event_id"])
        ),
    }


async def _snapshot(engine: AsyncEngine) -> Snapshot:
    async with engine.connect() as conn:
        ev = await conn.execute(
            text(
                "SELECT project_id, event_id, trace_id, sequence, safe_payload, "
                "parent_event_id, received_at FROM events ORDER BY 1, 2"
            )
        )
        tr = await conn.execute(
            text(
                "SELECT project_id, id, started_at, last_received_at FROM traces "
                "ORDER BY 1, 2"
            )
        )
        return {"events": [tuple(r) for r in ev], "traces": [tuple(r) for r in tr]}


def _rows_of(snap: Snapshot, project: UUID) -> Snapshot:
    return {k: [r for r in rows if r[0] == project] for k, rows in snap.items()}


async def _run(
    engine: AsyncEngine, ops: list[tuple[int, list[dict[str, Any]]]]
) -> None:
    await truncate_all(engine)
    async with engine.begin() as conn:
        for i, pid in enumerate(PROJECTS):
            await conn.execute(
                text("INSERT INTO projects (id, name, key_hash) VALUES (:id, :n, :h)"),
                {"id": pid, "n": f"p{i}", "h": f"h{i}"},
            )
    sm = async_sessionmaker(engine)

    owner: dict[UUID, int] = {}
    model_events: list[dict[UUID, tuple[Any, ...]]] = [{}, {}]
    model_traces: list[dict[UUID, datetime]] = [{}, {}]
    forbidden = [str(u) for u in [*PROJECTS, *TRACES, *EVENT_IDS]]

    for k, (p, batch) in enumerate(ops):
        pid, now = PROJECTS[p], NOW + timedelta(seconds=k)
        models = EventBatch.model_validate(
            {"events": [_wire(ev) for ev in batch]}
        ).events
        before = await _snapshot(engine)
        conflict = any(owner.get(ev["trace_id"], p) != p for ev in batch)
        session: AsyncSession
        if conflict:
            with pytest.raises(ApiError) as info:
                async with sm() as session, session.begin():
                    await ingest(session, pid, models, now)
            err = info.value
            assert (err.status, err.code) == (409, "trace_conflict")
            body = repr((err.code, err.message, err.details))
            assert not any(s in body for s in forbidden)
            assert await _snapshot(engine) == before  # nothing written or altered
            continue

        async with sm() as session, session.begin():
            await ingest(session, pid, models, now)
        for ev in batch:
            owner[ev["trace_id"]] = p
            model_traces[p][ev["trace_id"]] = now
            model_events[p].setdefault(
                ev["event_id"],
                (
                    pid,
                    ev["event_id"],
                    ev["trace_id"],
                    ev["sequence"],
                    {"amount": ev["amount"]},
                    ev["parent_event_id"],
                    now,
                ),
            )
        after = await _snapshot(engine)
        # The other project's rows are untouched by this batch.
        assert _rows_of(after, PROJECTS[1 - p]) == _rows_of(before, PROJECTS[1 - p])

    snap = await _snapshot(engine)
    for p, pid in enumerate(PROJECTS):
        mine = _rows_of(snap, pid)
        assert mine["events"] == sorted(model_events[p].values())
        assert mine["traces"] == sorted(
            (pid, tid, None, ts) for tid, ts in model_traces[p].items()
        )
    async with engine.connect() as conn:
        cross = await conn.execute(
            text(
                "SELECT count(*) FROM events e LEFT JOIN traces t "
                "ON t.id = e.trace_id AND t.project_id = e.project_id "
                "WHERE t.id IS NULL"
            )
        )
        assert cross.scalar_one() == 0  # every event's trace belongs to its project


# Property 8: CP-8 Project Isolation (prop_project_isolation)
# **Validates: Requirements 11.9, 16.1, 16.2, 16.4**
@settings(deadline=None)
@given(ops=_ops)
def test_prop_project_isolation(
    pg_engine: AsyncEngine, ops: list[tuple[int, list[dict[str, Any]]]]
) -> None:
    asyncio.run(_run(pg_engine, ops))
