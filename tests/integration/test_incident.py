"""Incident detection through the real collector (R1.9, R14.2-14.5).

Event shapes match what the SDK emits (blackbox.middleware / blackbox.hooks).
"""

import asyncio
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import FIXED_NOW, FixedClock

KEY = "bbk_test_0000000000000000000000000000000000000000000"
BATCH = "/api/v1/events/batch"
TRACE = "00000000-0000-0000-0000-0000000000aa"


@dataclass
class Collector:
    client: TestClient
    engine: AsyncEngine
    clock: FixedClock


def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.begin() as conn:
            return list((await conn.execute(text(sql))).all())

    return asyncio.run(q())


@pytest.fixture
def collector(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Collector]:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY)
    with TestClient(create_app(clock=clock)) as client:
        yield Collector(client, db_engine, clock)


def _ev(n: int, type_: str, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=n)),
        "trace_id": TRACE,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": operation,
        "safe_payload": payload,
    }


def _start(n: int = 1) -> dict[str, Any]:
    return _ev(n, "request_start", "POST", {})


def _end(n: int, status: Any, route: str = "/checkout") -> dict[str, Any]:
    payload = {"method": "POST", "route": route, "status_code": status}
    return _ev(n, "request_end", f"POST {route}", {**payload, "duration_ms": 3})


def _exception(n: int) -> dict[str, Any]:
    payload = {
        "exception_type": "RuntimeError",
        "file": "app.py",
        "function": "checkout",
        "line": 42,
    }
    return _ev(n, "exception", "POST /checkout", payload)


def _invariant(n: int, invariant_id: str = "balance_preserved") -> dict[str, Any]:
    payload = {"invariant_id": invariant_id}
    return _ev(n, "domain_event", "invariant_violation", payload)


def _post(c: Collector, events: list[dict[str, Any]]) -> None:
    r = c.client.post(
        BATCH, json={"events": events}, headers={"Authorization": "Bearer " + KEY}
    )
    assert r.status_code == 202, r.text


def _incidents(c: Collector) -> list[Any]:
    return _rows(c.engine, "SELECT * FROM incidents")


def _only_incident(c: Collector) -> Any:
    (row,) = _incidents(c)
    assert row.status == "OPEN"
    assert str(row.trace_id) == TRACE
    return row


def test_incident_http5xx(collector: Collector) -> None:
    _post(collector, [_start(), _end(2, 500)])
    inc = _only_incident(collector)
    assert (inc.trigger, inc.invariant_id) == ("http_5xx", None)
    assert inc.opened_at == inc.last_seen_at == FIXED_NOW


def test_incident_exception(collector: Collector) -> None:
    _post(collector, [_start(), _exception(2), _end(3, 500)])
    assert _only_incident(collector).trigger == "exception"


def test_incident_invariant(collector: Collector) -> None:
    _post(collector, [_start(), _invariant(2), _end(3, 200)])
    inc = _only_incident(collector)
    assert (inc.trigger, inc.invariant_id) == (
        "invariant_violation",
        "balance_preserved",
    )


@pytest.mark.parametrize("status", [200, 404, 499, True, "500"])
def test_incident_http200(collector: Collector, status: Any) -> None:
    """2xx/4xx and non-int status codes (bool, string) open no incident."""
    route = "<unmatched>" if status == 404 else "/checkout"
    _post(collector, [_start(), _end(2, status, route)])
    assert _incidents(collector) == []


def test_later_trigger_updates_last_seen_keeps_trigger(collector: Collector) -> None:
    _post(collector, [_start(), _end(3, 500)])
    collector.clock.advance(timedelta(minutes=5))
    _post(collector, [_exception(2)])  # lower sequence, later batch
    inc = _only_incident(collector)
    assert inc.trigger == "http_5xx"
    assert inc.opened_at == FIXED_NOW
    assert inc.last_seen_at == FIXED_NOW + timedelta(minutes=5)


def test_late_non_trigger_and_duplicate_keep_last_seen(collector: Collector) -> None:
    trigger = _end(3, 500)
    _post(collector, [_start(), trigger])
    collector.clock.advance(timedelta(minutes=5))
    _post(collector, [_ev(2, "domain_event", "checkout", {})])  # late non-trigger
    _post(collector, [trigger])  # duplicate re-post
    inc = _only_incident(collector)
    assert (inc.trigger, inc.opened_at, inc.last_seen_at) == (
        "http_5xx",
        FIXED_NOW,
        FIXED_NOW,
    )


def test_several_triggers_one_batch_lowest_sequence_wins(collector: Collector) -> None:
    _post(collector, [_start(), _end(4, 500), _exception(3), _invariant(2)])
    assert _only_incident(collector).trigger == "invariant_violation"


def test_sequence_tie_broken_by_event_id(collector: Collector) -> None:
    exc = {**_exception(2), "event_id": str(UUID(int=20))}
    inv = {**_invariant(2), "event_id": str(UUID(int=10))}  # lower event_id
    _post(collector, [_start(), exc, inv, _end(3, 500)])
    assert _only_incident(collector).trigger == "invariant_violation"
