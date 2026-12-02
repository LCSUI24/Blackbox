"""Arrival-order independence of the timeline and trace integrity (CP-5)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from api.ingestion import ingest
from api.schemas.events import EventBatch
from api.timeline import get_timeline
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests._db import truncate_all

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PROJECT = UUID("00000000-0000-0000-0000-0000000000a1")
TRACE = UUID(int=0xAA)
UNKNOWN_PARENT = UUID(int=0xDEAD)
TYPES = ["request_start", "domain_event", "state_snapshot", "exception", "request_end"]

Scenario = tuple[list[dict[str, Any]], list[list[int]], bool]


@st.composite
def _scenario(draw: st.DrawFn) -> Scenario:
    """One trace's events (mostly well-formed, sometimes with gaps, duplicate
    sequences, missing start/end, unknown parents), a shuffled split into
    batches, and whether each batch gets its own ``received_at``."""
    n = draw(st.integers(1, 10))
    ids = draw(st.permutations([UUID(int=i + 1) for i in range(n)]))  # id != order
    events = []
    for i in range(n):
        seq = i + 1
        if draw(st.integers(0, 4)) == 0:  # ~20%: gap or duplicate sequence
            seq = draw(st.integers(1, n + 1))
        default = "request_start" if i == 0 else "request_end" if i == n - 1 else None
        kind = (
            default
            if default and draw(st.integers(0, 4))
            else draw(st.sampled_from(TYPES))
        )
        parent = draw(st.none() | st.sampled_from([*ids, UNKNOWN_PARENT]))
        payload = {"status_code": draw(st.sampled_from([200, 500]))}
        events.append(
            {
                "event_id": str(ids[i]),
                "trace_id": str(TRACE),
                "sequence": seq,
                "recorded_at": (NOW - timedelta(seconds=60 - i)).isoformat(),
                "type": kind,
                "operation": "checkout",
                "safe_payload": payload if kind == "request_end" else {},
                "parent_event_id": str(parent) if parent else None,
            }
        )
    order = draw(st.permutations(range(n)))
    cuts = sorted(draw(st.sets(st.integers(1, n - 1)))) if n > 1 else []
    bounds = [0, *cuts, n]
    batches = [list(order[a:b]) for a, b in zip(bounds, bounds[1:], strict=False)]
    return events, batches, draw(st.booleans())


async def _run(
    engine: AsyncEngine,
    events: list[dict[str, Any]],
    batches: list[list[int]],
    received: list[datetime],
) -> tuple[list[tuple[int, UUID]], tuple[Any, ...]]:
    """Ingest ``batches`` (batch k at ``received[k]``) into a clean DB and return
    the timeline as ``(sequence, event_id)`` plus the trace's derived columns."""
    await truncate_all(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO projects (id, name, key_hash) VALUES (:id, 'p', 'h')"),
            {"id": PROJECT},
        )
    sm = async_sessionmaker(engine)
    session: AsyncSession
    for batch, at in zip(batches, received, strict=True):
        models = EventBatch.model_validate({"events": [events[i] for i in batch]})
        async with sm() as session, session.begin():
            await ingest(session, PROJECT, models.events, at)
    async with sm() as session:
        timeline = await get_timeline(session, PROJECT, TRACE)
        trace = (
            await session.execute(
                text(
                    "SELECT completeness, anomalies, started_at, ended_at, status "
                    "FROM traces WHERE project_id = :p AND id = :t"
                ),
                {"p": PROJECT, "t": TRACE},
            )
        ).one()
    return [(r.sequence, r.event_id) for r in timeline], tuple(trace)


# Property 5: CP-5 Arrival-Order Independence (prop_timeline_order_independent)
# **Validates: Requirements 13.7, 15.5**
@settings(deadline=None)
@given(scenario=_scenario())
def test_prop_timeline_order_independent(
    pg_engine: AsyncEngine, scenario: Scenario
) -> None:
    events, batches, distinct_clock = scenario
    canonical = [list(range(len(events)))]
    base_tl, base_trace = asyncio.run(_run(pg_engine, events, canonical, [NOW]))
    received = [
        NOW + timedelta(seconds=k if distinct_clock else 0) for k in range(len(batches))
    ]
    tl, trace = asyncio.run(_run(pg_engine, events, batches, received))

    # out_of_order_count is excluded: it measures arrival order (R15.6).
    assert trace == base_trace
    assert [s for s, _ in tl] == [s for s, _ in base_tl]
    seqs = [e["sequence"] for e in events]
    if not distinct_clock or len(set(seqs)) == len(seqs):
        assert tl == base_tl
    else:
        # R13.7 orders by sequence, received_at, event_id: events sharing a
        # sequence are ordered by arrival time first, then by event_id.
        batch_of = {
            UUID(events[i]["event_id"]): k for k, b in enumerate(batches) for i in b
        }
        assert sorted(tl) == sorted(base_tl)
        assert tl == sorted(tl, key=lambda r: (r[0], batch_of[r[1]], r[1]))
