"""Cross-project isolation gate (security gate 2; R16.1-16.4).

Project A records a complete failing trace (with an incident) through the real
collector. Project B then attacks it four ways, with the clock advanced so any
write to A's incident would move ``last_seen_at``. A's rows must stay
byte-identical.
"""

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.security.conftest import KEY_A, FixedClock, add_project, rows

KEY_B = "bbk_test_b000000000000000000000000000000000000000000"
PROJECT_B = UUID("00000000-0000-0000-0000-00000000000b")
TRACE_A = "00000000-0000-0000-0000-0000000000a1"
TRACE_B = "00000000-0000-0000-0000-0000000000b1"
BATCH = "/api/v1/events/batch"


def _ev(n: int, trace: str, seq: int, type_: str, **extra: Any) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=n)),
        "trace_id": trace,
        "sequence": seq,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": "checkout",
        "safe_payload": {},
        **extra,
    }


def _post(client: TestClient, key: str, events: list[dict[str, Any]]) -> Any:
    return client.post(
        BATCH, json={"events": events}, headers={"Authorization": f"Bearer {key}"}
    )


def _snapshot(engine: AsyncEngine, project_id: UUID) -> list[str]:
    out: list[str] = []
    for table, col in (
        ("projects", "id"),
        ("traces", "project_id"),
        ("events", "project_id"),
        ("incidents", "project_id"),
    ):
        sql = f"SELECT row_to_json(t)::text FROM {table} t WHERE {col} = :p"  # noqa: S608
        out += sorted(r[0] for r in rows(engine, sql, p=project_id))
    return out


@pytest.fixture
def setup(
    sec_engine: AsyncEngine, sec_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[TestClient, FixedClock]]:
    """Like ``sec_client`` but exposes the clock so B's writes happen later."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", sec_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "project-a")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY_A)
    monkeypatch.setenv("BLACKBOX_RETENTION_ENABLED", "false")
    clock = FixedClock()
    with TestClient(create_app(clock=clock)) as client:
        yield client, clock


def test_cross_project_isolation(
    setup: tuple[TestClient, FixedClock], sec_engine: AsyncEngine
) -> None:
    client, clock = setup
    a_events = [
        _ev(1, TRACE_A, 1, "request_start"),
        _ev(2, TRACE_A, 2, "domain_event"),
        _ev(3, TRACE_A, 3, "request_end", safe_payload={"status_code": 500}),
    ]
    assert _post(client, KEY_A, a_events).status_code == 202
    (project_a,) = rows(sec_engine, "SELECT id FROM projects")[0]
    add_project(sec_engine, PROJECT_B, KEY_B)

    trace_a = rows(sec_engine, "SELECT completeness FROM traces")
    assert trace_a == [("complete",)]
    assert rows(sec_engine, "SELECT trigger FROM incidents") == [("http_5xx",)]
    before = _snapshot(sec_engine, project_a)
    clock.current += timedelta(hours=1)  # any touch of A's incident would show

    # (1) B attaches a new event (an incident trigger) to A's trace -> 409.
    r = _post(
        client,
        KEY_B,
        [
            _ev(20, TRACE_B, 1, "request_start"),  # valid own event in same batch
            _ev(21, TRACE_A, 4, "exception"),
        ],
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "trace_conflict"
    for leaked in (str(project_a), TRACE_A, KEY_A, str(UUID(int=1))):
        assert leaked not in r.text
    assert _snapshot(sec_engine, PROJECT_B)[1:] == []  # only B's project row

    # (2) B's own trace names A's event as parent -> accepted, parent unresolved.
    b_events = [
        _ev(30, TRACE_B, 1, "request_start"),
        _ev(31, TRACE_B, 2, "domain_event", parent_event_id=str(UUID(int=2))),
        _ev(32, TRACE_B, 3, "request_end", safe_payload={"status_code": 500}),
    ]
    r = _post(client, KEY_B, b_events)
    assert r.status_code == 202, r.text
    trace_b = rows(
        sec_engine,
        "SELECT completeness, anomalies FROM traces WHERE project_id = :p",
        p=PROJECT_B,
    )
    assert trace_b == [("incomplete", ["missing_parent"])]

    # (3) A client-supplied project_id (A's) is rejected; nothing written.
    b_rows = _snapshot(sec_engine, PROJECT_B)
    r = _post(
        client,
        KEY_B,
        [_ev(40, TRACE_B, 4, "domain_event", project_id=str(project_a))],
    )
    assert r.status_code == 422
    reasons = {d["reason"] for d in r.json()["error"]["details"]}
    assert reasons == {"extra_forbidden"}
    assert str(project_a) not in r.text
    assert _snapshot(sec_engine, PROJECT_B) == b_rows

    # (4) B reuses A's event_id on its own trace: a separate row under the
    # composite PK (project_id, event_id) (R12.1, R16.1); A's row is untouched.
    r = _post(client, KEY_B, [_ev(2, TRACE_B, 4, "domain_event")])
    assert r.status_code == 202, r.text
    assert r.json() == {"accepted": 1, "duplicates": 0}
    owners = rows(
        sec_engine,
        "SELECT project_id, trace_id FROM events WHERE event_id = :e ORDER BY 1",
        e=UUID(int=2),
    )
    assert sorted(owners) == sorted(
        [(project_a, UUID(TRACE_A)), (PROJECT_B, UUID(TRACE_B))]
    )

    # A is byte-identical, including its incident's last_seen_at.
    assert _snapshot(sec_engine, project_a) == before
    b_incidents = rows(
        sec_engine, "SELECT count(*) FROM incidents WHERE project_id = :p", p=PROJECT_B
    )
    assert b_incidents == [(1,)]  # B's own 500 opened B's own incident
