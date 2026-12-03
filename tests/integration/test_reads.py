"""Read API detail endpoints (R1.8-1.10, 2.1, 2.2, 2.7, 5, 7, 8, 22.1).

Data goes in through the real Collector; project B is inserted directly.
"""

import asyncio
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.main import create_app
from api.tables import projects
from fastapi.testclient import TestClient
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import FixedClock

KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
B_KEY = "bbk_test_b000000000000000000000000000000000000000000"
B_READ_KEY = "bbr_test_b000000000000000000000000000000000000000000"
T1 = "00000000-0000-0000-0000-0000000000aa"  # complete, http_5xx, snapshots
T2 = "00000000-0000-0000-0000-0000000000bb"  # exception, non-int status_code
UNKNOWN = "00000000-0000-0000-0000-00000000ffff"
UTC_RE = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?Z$")
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

SUMMARY_KEYS = {
    "id",
    "started_at",
    "ended_at",
    "last_received_at",
    "status",
    "completeness",
    "anomalies",
    "out_of_order_count",
    "event_count",
    "incident_id",
    "method",
    "route",
    "status_code",
    "duration_ms",
}
INCIDENT_KEYS = {
    "id",
    "trace_id",
    "status",
    "trigger",
    "invariant_id",
    "opened_at",
    "last_seen_at",
    "method",
    "route",
    "status_code",
    "completeness",
    "trace",
}
EVENT_KEYS = {
    "event_id",
    "sequence",
    "type",
    "operation",
    "safe_payload",
    "missing_fields",
    "parent_event_id",
    "recorded_at",
    "received_at",
}
SNAPSHOT_KEYS = {"event_id", "sequence", "operation", "pre", "post", "missing_fields"}


@dataclass
class Reads:
    client: TestClient
    engine: AsyncEngine


def _ev(trace: str, n: int, type_: str, op: str, payload: Any) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=int(trace[-2:], 16) * 100 + n)),
        "trace_id": trace,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": op,
        "safe_payload": payload,
    }


def _end(trace: str, n: int, status: Any) -> dict[str, Any]:
    payload = {"method": "POST", "route": "/checkout", "status_code": status}
    return _ev(trace, n, "request_end", "POST /checkout", {**payload, "duration_ms": 3})


T1_EVENTS = [
    _ev(T1, 1, "request_start", "POST", {}),
    _ev(
        T1,
        2,
        "state_snapshot",
        "checkout",
        {
            "pre": {"balance": 500_000, "order_count": 0},
            "post": {"balance": 350_000, "order_count": 0},
        },
    ),
    _ev(T1, 3, "state_snapshot", "checkout", {"pre": [1, 2], "post": "x"}),
    _ev(T1, 4, "state_snapshot", "checkout", {}),
    _end(T1, 5, 500),
]
T2_EVENTS = [
    _ev(T2, 1, "request_start", "POST", {}),
    _ev(T2, 2, "exception", "POST /checkout", {"exception_type": "RuntimeError"}),
    _end(T2, 3, "500"),
]


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + key}


def _scalar(engine: AsyncEngine, sql: str, **params: Any) -> Any:
    async def q() -> Any:
        async with engine.connect() as conn:
            return (await conn.execute(text(sql), params)).scalar_one()

    return asyncio.run(q())


@pytest.fixture
def reads(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Reads]:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
    with TestClient(create_app(clock=clock)) as client:

        async def add_b() -> None:
            async with db_engine.begin() as conn:
                await conn.execute(
                    insert(projects).values(
                        name="b",
                        key_hash=hash_key(B_KEY),
                        read_key_hash=hash_key(B_READ_KEY),
                    )
                )

        asyncio.run(add_b())
        for batch in (T1_EVENTS, T2_EVENTS):
            r = client.post(
                "/api/v1/events/batch", json={"events": batch}, headers=_bearer(KEY)
            )
            assert r.status_code == 202, r.text
        yield Reads(client, db_engine)


def _get(r: Reads, path: str, key: str = READ_KEY) -> Any:
    return r.client.get("/api/v1" + path, headers=_bearer(key))


def _ok(r: Reads, path: str) -> Any:
    resp = _get(r, path)
    assert resp.status_code == 200, resp.text
    assert not [h for h in resp.headers if h.lower().startswith("access-control-")]
    return resp.json()


def _incident_id(r: Reads, trace: str) -> str:
    sql = "SELECT id FROM incidents WHERE trace_id = :t"
    return str(_scalar(r.engine, sql, t=UUID(trace)))


def _assert_formats(obj: dict[str, Any], uuids: set[str], times: set[str]) -> None:
    for k in uuids:
        if obj[k] is not None:
            assert UUID_RE.match(obj[k]), (k, obj[k])
    for k in times:
        if obj[k] is not None:
            assert UTC_RE.match(obj[k]), (k, obj[k])


def _assert_summary(s: dict[str, Any]) -> None:
    assert set(s) == SUMMARY_KEYS
    _assert_formats(
        s, {"id", "incident_id"}, {"started_at", "ended_at", "last_received_at"}
    )


def test_trace_detail(reads: Reads) -> None:
    s = _ok(reads, f"/traces/{T1.upper()}")
    _assert_summary(s)
    assert s == {
        "id": T1,
        "started_at": "2026-01-01T11:59:59Z",
        "ended_at": "2026-01-01T11:59:59Z",
        "last_received_at": "2026-01-01T12:00:00Z",
        "status": 500,
        "completeness": "complete",
        "anomalies": [],
        "out_of_order_count": 0,
        "event_count": 5,
        "incident_id": _incident_id(reads, T1),
        "method": "POST",
        "route": "/checkout",
        "status_code": 500,
        "duration_ms": 3,
    }


def test_trace_detail_non_int_status_code_is_null(reads: Reads) -> None:
    s = _ok(reads, f"/traces/{T2}")
    assert (s["status"], s["status_code"], s["method"]) == (None, None, "POST")


def test_incident_detail(reads: Reads) -> None:
    iid = _incident_id(reads, T1)
    d = _ok(reads, f"/incidents/{iid}")
    assert set(d) == INCIDENT_KEYS
    _assert_formats(d, {"id", "trace_id"}, {"opened_at", "last_seen_at"})
    _assert_summary(d["trace"])
    assert {k: v for k, v in d.items() if k != "trace"} == {
        "id": iid,
        "trace_id": T1,
        "status": "OPEN",
        "trigger": "http_5xx",
        "invariant_id": None,
        "opened_at": "2026-01-01T12:00:00Z",
        "last_seen_at": "2026-01-01T12:00:00Z",
        "method": "POST",
        "route": "/checkout",
        "status_code": 500,
        "completeness": "complete",
    }
    assert d["trace"] == _ok(reads, f"/traces/{T1}")


def test_incident_detail_non_int_status_code_is_null(reads: Reads) -> None:
    d = _ok(reads, f"/incidents/{_incident_id(reads, T2)}")
    assert (d["trigger"], d["status_code"], d["trace"]["status_code"]) == (
        "exception",
        None,
        None,
    )


def test_events(reads: Reads) -> None:
    body = _ok(reads, f"/traces/{T1}/events")
    assert set(body) == {"items", "truncated"}
    assert body["truncated"] is False
    items = body["items"]
    for e in items:
        assert set(e) == EVENT_KEYS
        _assert_formats(
            e, {"event_id", "parent_event_id"}, {"recorded_at", "received_at"}
        )
    assert [e["sequence"] for e in items] == [1, 2, 3, 4, 5]
    assert [e["event_id"] for e in items] == [ev["event_id"] for ev in T1_EVENTS]
    assert items[2]["safe_payload"] == {"pre": [1, 2], "post": "x"}  # stored as-is
    assert items[4]["safe_payload"]["status_code"] == 500


def test_state_normalizes_malformed_snapshots(reads: Reads) -> None:
    body = _ok(reads, f"/traces/{T1}/state")
    assert set(body) == {"items", "truncated"}
    assert body["truncated"] is False
    items = body["items"]
    for s in items:
        assert set(s) == SNAPSHOT_KEYS
        assert UUID_RE.match(s["event_id"])
    assert [(s["sequence"], s["pre"], s["post"]) for s in items] == [
        (
            2,
            {"balance": 500_000, "order_count": 0},
            {"balance": 350_000, "order_count": 0},
        ),
        (3, {}, {}),
        (4, {}, {}),
    ]
    assert _ok(reads, f"/traces/{T2}/state") == {"items": [], "truncated": False}


@pytest.mark.parametrize(
    "path",
    ["/traces/{t}", "/traces/{t}/events", "/traces/{t}/state", "/incidents/{i}"],
)
def test_foreign_and_unknown_ids_identical_404(reads: Reads, path: str) -> None:
    own = path.format(t=T1, i=_incident_id(reads, T1))
    unknown = _get(reads, path.format(t=UNKNOWN, i=UNKNOWN))
    foreign = _get(reads, own, key=B_READ_KEY)
    assert unknown.status_code == foreign.status_code == 404
    assert unknown.content == foreign.content
    assert foreign.json() == {
        "error": {"code": "not_found", "message": "Resource not found", "details": []}
    }
    assert _get(reads, own).status_code == 200  # A itself still reads it


@pytest.mark.parametrize(
    ("path", "field"),
    [
        ("/traces/not-a-uuid", "trace_id"),
        ("/traces/not-a-uuid/events", "trace_id"),
        ("/traces/not-a-uuid/state", "trace_id"),
        ("/incidents/not-a-uuid", "id"),
    ],
)
def test_bad_uuid_422(reads: Reads, path: str, field: str) -> None:
    r = _get(reads, path)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert [(d["field"], d["event_index"]) for d in r.json()["error"]["details"]] == [
        (field, None)
    ]
    assert "not-a-uuid" not in r.text


@pytest.mark.parametrize(
    "path", ["/traces/{t}", "/traces/{t}/events", "/traces/{t}/state", "/incidents/{i}"]
)
def test_unknown_query_param_422(reads: Reads, path: str) -> None:
    p = path.format(t=T1, i=_incident_id(reads, T1))
    r = _get(reads, p + "?colour=SEEDED-SECRET-1")
    assert r.status_code == 422
    assert r.json()["error"]["details"] == [
        {"event_index": None, "field": "colour", "reason": "extra_forbidden"}
    ]
    assert "SEEDED-SECRET-1" not in r.text


@pytest.mark.parametrize(
    "path", ["/traces/{t}", "/traces/{t}/events", "/traces/{t}/state", "/incidents/{i}"]
)
def test_post_405(reads: Reads, path: str) -> None:
    p = "/api/v1" + path.format(t=T1, i=_incident_id(reads, T1))
    r = reads.client.post(p, json={}, headers=_bearer(READ_KEY))
    assert r.status_code == 405
    assert r.json()["error"]["code"] == "method_not_allowed"
    assert not [h for h in r.headers if h.lower().startswith("access-control-")]


def test_no_cors_on_preflight(reads: Reads) -> None:
    r = reads.client.options(
        f"/api/v1/traces/{T1}",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert not [h for h in r.headers if h.lower().startswith("access-control-")]


ITEM_KEYS = INCIDENT_KEYS - {"trace"}
T3 = "00000000-0000-0000-0000-0000000000cc"
T4 = "00000000-0000-0000-0000-0000000000dd"


def _add_later_incidents(r: Reads, clock: FixedClock) -> None:
    """T3 and T4 open one and two minutes after T1/T2, which tie at 12:00."""
    for trace in (T3, T4):
        clock.advance(timedelta(minutes=1))
        batch = [_ev(trace, 1, "request_start", "POST", {}), _end(trace, 2, 503)]
        resp = r.client.post(
            "/api/v1/events/batch", json={"events": batch}, headers=_bearer(KEY)
        )
        assert resp.status_code == 202, resp.text


def _expected_order(r: Reads) -> list[str]:
    tied = sorted((UUID(_incident_id(r, t)) for t in (T1, T2)), reverse=True)
    return [_incident_id(r, T4), _incident_id(r, T3), *map(str, tied)]


def test_incident_list_newest_first_with_id_tiebreak(
    reads: Reads, clock: FixedClock
) -> None:
    _add_later_incidents(reads, clock)
    body = _ok(reads, "/incidents")
    assert set(body) == {"items", "next_cursor"}
    assert body["next_cursor"] is None
    items = body["items"]
    for it in items:
        assert set(it) == ITEM_KEYS
        _assert_formats(it, {"id", "trace_id"}, {"opened_at", "last_seen_at"})
    assert [it["id"] for it in items] == _expected_order(reads)
    by_trace = {it["trace_id"]: it for it in items}
    assert by_trace[T4]["opened_at"] == "2026-01-01T12:02:00Z"
    assert (by_trace[T4]["status_code"], by_trace[T4]["trigger"]) == (503, "http_5xx")
    assert by_trace[T2]["status_code"] is None  # non-int "500"
    assert {k: by_trace[T1][k] for k in ("method", "route", "completeness")} == {
        "method": "POST",
        "route": "/checkout",
        "completeness": "complete",
    }
    assert _get(reads, "/incidents", key=B_READ_KEY).json() == {
        "items": [],
        "next_cursor": None,
    }


@pytest.mark.parametrize("limit", [1, 3])
def test_incident_list_cursor_walk(reads: Reads, clock: FixedClock, limit: int) -> None:
    _add_later_incidents(reads, clock)
    seen: list[str] = []
    path = f"/incidents?limit={limit}"
    while True:
        body = _ok(reads, path)
        assert 0 < len(body["items"]) <= limit
        seen += [it["id"] for it in body["items"]]
        if body["next_cursor"] is None:
            break
        assert len(body["items"]) == limit
        path = f"/incidents?limit={limit}&cursor={body['next_cursor']}"
    assert seen == _expected_order(reads)


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("limit=0", "limit"),
        ("limit=101", "limit"),
        ("limit=x", "limit"),
        ("cursor=SEEDED-SECRET-2!", "cursor"),
        ("cursor=SEEDEDSECRET3", "cursor"),  # base64 alphabet, not a cursor
    ],
)
def test_incident_list_bad_params_422(reads: Reads, query: str, field: str) -> None:
    r = _get(reads, "/incidents?" + query)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert [(d["field"], d["event_index"]) for d in err["details"]] == [(field, None)]
    assert "SEEDED" not in r.text
