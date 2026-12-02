"""Ingestion writer tests (R6.6, R10.1, R10.3, R10.4, R11.9, R12.2-12.4, R13.8,
R16.2): counts, dedup, cross-project 409, atomic rollback, redaction, clock.
"""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import pytest
from api import ingestion
from api.clock import Clock
from api.errors import ApiError
from api.keys import hash_key
from api.main import create_app
from api.schemas.events import EventBatch
from api.timeline import get_timeline
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)  # conftest.FixedClock default
KEY_A = "bbk_test_0000000000000000000000000000000000000000000"
KEY_B = "bbk_test_b000000000000000000000000000000000000000000"
SECRET = "SEEDED-SECRET-4"  # noqa: S105 - planted to prove it is never stored
BATCH = "/api/v1/events/batch"
TRACE_A = "00000000-0000-0000-0000-0000000000aa"
TRACE_B = "00000000-0000-0000-0000-0000000000bb"
PROJECT_B = UUID("00000000-0000-0000-0000-00000000000b")
ALL_EVENTS = "SELECT * FROM events ORDER BY project_id, event_id"
ALL_TRACES = "SELECT * FROM traces ORDER BY project_id, id"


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


def _exec(engine: AsyncEngine, sql: str, **params: Any) -> None:
    async def q() -> None:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params)

    asyncio.run(q())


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
        _exec(
            db_engine,
            "INSERT INTO projects (id, name, key_hash) VALUES (:id, 'b', :h)",
            id=PROJECT_B,
            h=hash_key(KEY_B),
        )
        yield Collector(client, pid, db_engine)


def _event(n: int, trace: str = TRACE_A, **overrides: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": str(UUID(int=n)),
        "trace_id": trace,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": "domain_event",
        "operation": "checkout",
        "safe_payload": {},
    }
    ev.update(overrides)
    return ev


def _post(c: Collector, events: list[dict[str, Any]], key: str = KEY_A) -> Any:
    return c.client.post(
        BATCH, json={"events": events}, headers={"Authorization": "Bearer " + key}
    )


def test_202_counts_redaction_and_clock(collector: Collector) -> None:
    payload = {"amount": 150_000, "db_password": SECRET, "items": [{"token": SECRET}]}
    r = _post(collector, [_event(1, safe_payload=payload), _event(2), _event(3)])
    assert r.status_code == 202, r.text
    assert r.json() == {"accepted": 3, "duplicates": 0}

    rows = _rows(collector.engine, "SELECT * FROM events ORDER BY sequence")
    assert len(rows) == 3
    assert rows[0].safe_payload == {"amount": 150_000, "items": [{}]}
    assert SECRET not in str(rows)
    assert all(row.received_at == FIXED_NOW for row in rows)
    assert all(row.project_id == collector.project_id for row in rows)
    (trace,) = _rows(collector.engine, ALL_TRACES)
    assert trace.last_received_at == FIXED_NOW


def test_dedup_duplicate_event(collector: Collector) -> None:
    assert _post(collector, [_event(1, safe_payload={"amount": 1})]).status_code == 202
    before = _rows(collector.engine, ALL_EVENTS)

    r = _post(collector, [_event(1, safe_payload={"amount": 999}, sequence=7)])
    assert r.status_code == 202
    assert r.json() == {"accepted": 0, "duplicates": 1}
    assert _rows(collector.engine, ALL_EVENTS) == before  # first row untouched


def test_intra_batch_duplicate_stored_once(collector: Collector) -> None:
    first = _event(1, safe_payload={"amount": 1})
    r = _post(collector, [first, _event(1, safe_payload={"amount": 2}), first])
    assert r.json() == {"accepted": 1, "duplicates": 2}
    (row,) = _rows(collector.engine, ALL_EVENTS)
    assert row.safe_payload == {"amount": 1}  # first copy wins


def test_cross_project_409_zero_writes(collector: Collector) -> None:
    assert _post(collector, [_event(1)]).status_code == 202
    events_before = _rows(collector.engine, ALL_EVENTS)
    traces_before = _rows(collector.engine, ALL_TRACES)

    # B's batch mixes a fresh trace with A's trace: nothing of it may land.
    r = _post(collector, [_event(10, trace=TRACE_B), _event(11)], key=KEY_B)
    assert r.status_code == 409
    assert r.json() == {
        "error": {
            "code": "trace_conflict",
            "message": "Trace belongs to another project",
            "details": [],
        }
    }
    assert TRACE_A not in r.text and str(collector.project_id) not in r.text
    assert _rows(collector.engine, ALL_EVENTS) == events_before
    assert _rows(collector.engine, ALL_TRACES) == traces_before


def test_race_conflict_maps_to_409(collector: Collector) -> None:
    """A owns the trace between B's ownership check and B's upsert -> 409."""
    batch = EventBatch.model_validate({"events": [_event(1)]}).events
    engine = collector.engine
    a_id = collector.project_id

    class RaceSession:
        """Commits A's trace right after B's first query (the ownership check)."""

        def __init__(self, inner: AsyncSession) -> None:
            self.inner, self.calls = inner, 0

        async def execute(self, *args: Any, **kwargs: Any) -> Any:
            result = await self.inner.execute(*args, **kwargs)
            self.calls += 1
            if self.calls == 1:
                async with engine.begin() as other:
                    await other.execute(
                        text(
                            "INSERT INTO traces (project_id, id, last_received_at) "
                            "VALUES (:p, :t, now())"
                        ),
                        {"p": a_id, "t": TRACE_A},
                    )
            return result

    async def run() -> None:
        maker = async_sessionmaker(engine)
        async with maker() as session, session.begin():
            await ingestion.ingest(
                RaceSession(session),  # type: ignore[arg-type]
                PROJECT_B,
                batch,
                FIXED_NOW,
            )

    with pytest.raises(ApiError) as exc:
        asyncio.run(run())
    assert (exc.value.status, exc.value.code) == (409, "trace_conflict")
    assert _rows(engine, "SELECT count(*) FROM events")[0][0] == 0
    (trace,) = _rows(engine, ALL_TRACES)
    assert trace.project_id == a_id


def test_failure_mid_transaction_leaves_zero_rows(
    collector: Collector, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def boom(*_: Any) -> None:
        raise RuntimeError("forced failure after inserts")

    monkeypatch.setattr(ingestion, "after_insert", boom)
    with pytest.raises(RuntimeError, match="forced failure"):
        _post(collector, [_event(1), _event(2)])
    assert _rows(collector.engine, "SELECT count(*) FROM events")[0][0] == 0
    assert _rows(collector.engine, "SELECT count(*) FROM traces")[0][0] == 0


def test_complete_trace_derived_columns_and_timeline(collector: Collector) -> None:
    """R13.2, R13.7, R15.4: derived trace columns and timeline order."""
    end = _event(
        3,
        type="request_end",
        recorded_at="2026-01-01T11:59:59.5+00:00",
        safe_payload={"status_code": 500},
    )
    # Arrives 3, 1, 2: two events below the running max -> out_of_order_count 2.
    r = _post(collector, [end, _event(1, type="request_start"), _event(2)])
    assert r.json() == {"accepted": 3, "duplicates": 0}

    (trace,) = _rows(collector.engine, ALL_TRACES)
    assert (trace.completeness, trace.anomalies) == ("complete", [])
    assert trace.status == 500
    assert trace.started_at == datetime(2026, 1, 1, 11, 59, 59, tzinfo=UTC)
    assert trace.ended_at == datetime(2026, 1, 1, 11, 59, 59, 500_000, tzinfo=UTC)
    assert (trace.max_sequence_seen, trace.out_of_order_count) == (3, 2)

    # A duplicate re-post changes no counter.
    assert _post(collector, [_event(1, type="request_start")]).status_code == 202
    (again,) = _rows(collector.engine, ALL_TRACES)
    assert again.out_of_order_count == 2

    async def timeline() -> list[Any]:
        maker = async_sessionmaker(collector.engine)
        async with maker() as session:
            mine = await get_timeline(session, collector.project_id, UUID(TRACE_A))
            other = await get_timeline(session, PROJECT_B, UUID(TRACE_A))
            assert other == []  # filtered by project_id
            return mine

    assert [row.sequence for row in asyncio.run(timeline())] == [1, 2, 3]
