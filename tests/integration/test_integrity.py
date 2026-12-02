"""Trace-integrity tests through the real collector (R15.2-15.4, R15.6, R16.3)."""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import pytest
from api.clock import Clock
from api.keys import hash_key
from api.main import create_app
from api.timeline import get_timeline
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

KEY_A = "bbk_test_0000000000000000000000000000000000000000000"
KEY_B = "bbk_test_b000000000000000000000000000000000000000000"
BATCH = "/api/v1/events/batch"
TRACE_A = "00000000-0000-0000-0000-0000000000aa"
TRACE_B = "00000000-0000-0000-0000-0000000000bb"
PROJECT_B = UUID("00000000-0000-0000-0000-00000000000b")


@dataclass
class Collector:
    client: TestClient
    project_id: UUID
    engine: AsyncEngine


def _rows(engine: AsyncEngine, sql: str, **params: Any) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.begin() as conn:
            return list((await conn.execute(text(sql), params)).all())

    return asyncio.run(q())


@pytest.fixture
def collector(
    db_engine: AsyncEngine,
    db_url: str,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Collector]:
    """Real app with project A bootstrapped from env and project B inserted."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY_A)
    with TestClient(create_app(clock=clock)) as client:
        (pid,) = _rows(db_engine, "SELECT id FROM projects")[0]

        async def add_b() -> None:
            async with db_engine.begin() as conn:
                await conn.execute(
                    text(
                        "INSERT INTO projects (id, name, key_hash) VALUES (:i, 'b', :h)"
                    ),
                    {"i": PROJECT_B, "h": hash_key(KEY_B)},
                )

        asyncio.run(add_b())
        yield Collector(client, pid, db_engine)


def _event(n: int, type_: str = "domain_event", **overrides: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": str(UUID(int=n)),
        "trace_id": TRACE_A,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": "checkout",
        "safe_payload": {},
    }
    ev.update(overrides)
    return ev


def _post(c: Collector, events: list[dict[str, Any]], key: str = KEY_A) -> None:
    r = c.client.post(
        BATCH, json={"events": events}, headers={"Authorization": "Bearer " + key}
    )
    assert r.status_code == 202, r.text


def _trace(c: Collector, project_id: UUID, trace: str = TRACE_A) -> Any:
    (row,) = _rows(
        c.engine,
        "SELECT * FROM traces WHERE project_id = :p AND id = :t",
        p=project_id,
        t=trace,
    )
    return row


def _timeline(c: Collector) -> list[int]:
    async def q() -> list[int]:
        async with async_sessionmaker(c.engine)() as session:
            rows = await get_timeline(session, c.project_id, UUID(TRACE_A))
            return [r.sequence for r in rows]

    return asyncio.run(q())


def test_sequence_gap(collector: Collector) -> None:
    _post(collector, [_event(1, "request_start"), _event(3, "request_end")])
    trace = _trace(collector, collector.project_id)
    assert (trace.completeness, trace.anomalies) == ("incomplete", ["sequence_gap"])


def test_duplicate_sequence(collector: Collector) -> None:
    dup = _event(9, sequence=2)  # different event_id, same sequence as event 2
    _post(
        collector,
        [_event(1, "request_start"), _event(2), dup, _event(3, "request_end")],
    )
    rows = _rows(collector.engine, "SELECT event_id FROM events WHERE sequence = 2")
    assert {r.event_id for r in rows} == {UUID(int=2), UUID(int=9)}
    trace = _trace(collector, collector.project_id)
    assert (trace.completeness, trace.anomalies) == (
        "incomplete",
        ["duplicate_sequence"],
    )


def test_out_of_order(collector: Collector) -> None:
    _post(collector, [_event(1, "request_start"), _event(4, "request_end")])
    _post(collector, [_event(3), _event(2)])  # both below the stored max 4
    trace = _trace(collector, collector.project_id)
    assert trace.out_of_order_count == 2
    assert (trace.completeness, trace.anomalies) == ("complete", [])
    stored = _rows(collector.engine, "SELECT event_id, sequence FROM events")
    assert all(r.event_id == UUID(int=r.sequence) for r in stored)  # values intact
    assert _timeline(collector) == [1, 2, 3, 4]


def test_late_parent(collector: Collector) -> None:
    child = _event(2, parent_event_id=str(UUID(int=3)))
    _post(collector, [_event(1, "request_start"), child, _event(4, "request_end")])
    trace = _trace(collector, collector.project_id)
    assert (trace.completeness, trace.anomalies) == (
        "incomplete",
        ["missing_parent", "sequence_gap"],
    )

    _post(collector, [_event(3)])  # the parent arrives late
    trace = _trace(collector, collector.project_id)
    assert (trace.completeness, trace.anomalies) == ("complete", [])


def test_cross_project_parent_stays_missing(collector: Collector) -> None:
    _post(collector, [_event(1, "request_start"), _event(2, "request_end")])
    a_parent = str(UUID(int=2))  # exists, but only in project A

    b_events = [
        _event(11, "request_start", trace_id=TRACE_B, sequence=1),
        _event(12, trace_id=TRACE_B, sequence=2, parent_event_id=a_parent),
        _event(13, "request_end", trace_id=TRACE_B, sequence=3),
    ]
    _post(collector, b_events, key=KEY_B)
    trace = _trace(collector, PROJECT_B, TRACE_B)
    assert (trace.completeness, trace.anomalies) == ("incomplete", ["missing_parent"])
    assert _trace(collector, collector.project_id).completeness == "complete"
