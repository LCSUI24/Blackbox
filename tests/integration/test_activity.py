"""Activity_API: GET /api/v1/overview/activity (visual-redesign R1.1-R1.8).

Rows are inserted directly so every timestamp is exact; FIXED_NOW is 12:00 UTC.
"""

import asyncio
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.main import create_app
from api.tables import (
    events,
    incidents,
    projects,
    test_artifacts,
    traces,
    verifications,
)
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import truncate_all
from tests.integration.conftest import FIXED_NOW, FixedClock

A, B = UUID(int=0xA), UUID(int=0xB)
A_KEY = "bbk_test_a000000000000000000000000000000000000000000"
A_READ = "bbr_test_a000000000000000000000000000000000000000000"
B_KEY = "bbk_test_b000000000000000000000000000000000000000000"
B_READ = "bbr_test_b000000000000000000000000000000000000000000"
PATH = "/api/v1/overview/activity"
HOUR = timedelta(hours=1)
ZERO_CLASSES = {"1xx": 0, "2xx": 0, "3xx": 0, "4xx": 0, "5xx": 0, "none": 0}

# (trace id, project, last_received_at, status, incident opened_at or None)
TraceRow = tuple[UUID, UUID, datetime, int | None, datetime | None]


def at(h: int, m: int = 0) -> datetime:
    """A time on FIXED_NOW's day (2026-01-01, UTC)."""
    return datetime(2026, 1, 1, h, m, tzinfo=UTC)


OLD = datetime(2025, 12, 31, 12, 59, 59, tzinfo=UTC)  # 1 s before the 24h start
T1, T2, T3, T4, T_OLD, T_B = (UUID(int=0x100 + i) for i in range(6))
TRACES: list[TraceRow] = [
    (T1, A, at(11, 30), 500, at(11, 30)),
    (T2, A, at(11, 10), 200, None),
    (T3, A, at(9, 5), None, at(9, 5)),  # no recorded status: 'none', never 2xx
    (T4, A, at(12), 404, None),
    (T_OLD, A, OLD, 200, OLD),
    (T_B, B, at(11), 201, at(11)),
]
# (received_at, safe_payload, type) on T1; only non-negative JSON ints count.
LATENCY: list[tuple[datetime, dict[str, Any], str]] = [
    (at(11, 1), {"duration_ms": 10}, "request_end"),
    (at(11, 2), {"duration_ms": 20}, "request_end"),
    (at(11, 3), {"duration_ms": 30}, "request_end"),
    (at(11, 4), {"duration_ms": 40}, "request_end"),
    (at(11, 5), {"duration_ms": "12"}, "request_end"),
    (at(11, 6), {"duration_ms": -1}, "request_end"),
    (at(11, 7), {"duration_ms": 1.5}, "request_end"),
    (at(11, 8), {"duration_ms": True}, "request_end"),
    (at(11, 9), {}, "request_end"),
    (at(11, 10), {"duration_ms": 999}, "domain_event"),
    (at(10, 15), {"duration_ms": 100}, "request_end"),
    (OLD, {"duration_ms": 5000}, "request_end"),
]
# (project, verdict, created_at)
VERDICTS = [
    (A, "VERIFIED", at(11)),
    (A, "VERIFIED", at(5)),
    (A, "INCONCLUSIVE", at(12)),
    (A, "NOT_VERIFIED", OLD),
    (B, "NOT_VERIFIED", at(11)),
]


async def _seed(
    engine: AsyncEngine,
    trace_rows: Sequence[TraceRow],
    latency: Sequence[tuple[datetime, dict[str, Any], str]] = (),
    verdicts: Sequence[tuple[UUID, str, datetime]] = (),
) -> None:
    await truncate_all(engine)
    async with engine.begin() as conn:
        for pid, key, rkey in ((A, A_KEY, A_READ), (B, B_KEY, B_READ)):
            await conn.execute(
                insert(projects).values(
                    id=pid,
                    name=str(pid),
                    key_hash=hash_key(key),
                    read_key_hash=hash_key(rkey),
                )
            )
        incident_of: dict[UUID, UUID] = {}
        for tid, pid, last, status, opened in trace_rows:
            await conn.execute(
                insert(traces).values(
                    project_id=pid, id=tid, last_received_at=last, status=status
                )
            )
            if opened is not None:
                incident_of[pid] = iid = UUID(int=tid.int + 0x10000)
                await conn.execute(
                    insert(incidents).values(
                        id=iid,
                        project_id=pid,
                        trace_id=tid,
                        trigger="http_5xx",
                        opened_at=opened,
                        last_seen_at=opened,
                    )
                )
        for n, (received, payload, type_) in enumerate(latency, start=1):
            await conn.execute(
                insert(events).values(
                    project_id=A,
                    event_id=UUID(int=0x20000 + n),
                    trace_id=T1,
                    sequence=n,
                    type=type_,
                    operation="POST /checkout",
                    safe_payload=payload,
                    recorded_at=received,
                    received_at=received,
                )
            )
        for n, (pid, verdict, created) in enumerate(verdicts, start=1):
            artifact = UUID(int=0x30000 + n)
            await conn.execute(
                insert(test_artifacts).values(
                    project_id=pid,
                    id=artifact,
                    incident_id=incident_of[pid],
                    adapter="checkout_v1",
                    invariant_id="failed_checkout_keeps_balance",
                    fixture={},
                    code="",
                    test_hash="a" * 64,
                    fixture_hash="b" * 64,
                    created_at=created,
                )
            )
            await conn.execute(
                insert(verifications).values(
                    project_id=pid,
                    test_artifact_id=artifact,
                    verdict=verdict,
                    buggy_run={},
                    fixed_run={},
                    started_at=created,
                    finished_at=created,
                    created_at=created,
                )
            )


@pytest.fixture
def client(
    db_engine: AsyncEngine, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[TestClient]:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_RETENTION_ENABLED", "false")  # keep OLD rows
    for name in ("PROJECT_NAME", "PROJECT_KEY", "PROJECT_IS_DEMO", "READ_KEY"):
        monkeypatch.delenv("BLACKBOX_BOOTSTRAP_" + name, raising=False)
    with TestClient(create_app(clock=FixedClock())) as c:
        yield c


@pytest.fixture
def seeded(client: TestClient, db_engine: AsyncEngine) -> TestClient:
    asyncio.run(_seed(db_engine, TRACES, LATENCY, VERDICTS))
    return client


def _get(c: TestClient, query: str = "", key: str = A_READ) -> Any:
    return c.get(PATH + query, headers={"Authorization": "Bearer " + key})


def _ok(c: TestClient, query: str = "", key: str = A_READ) -> dict[str, Any]:
    r = _get(c, query, key)
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _ts(iso: str) -> datetime:
    return datetime.fromisoformat(iso)


def _counts(points: list[dict[str, Any]]) -> dict[datetime, int]:
    return {_ts(p["t"]): p["count"] for p in points if p["count"]}


@pytest.mark.parametrize(
    ("query", "n", "size", "start"),
    [
        ("", 24, 3600, datetime(2025, 12, 31, 13, tzinfo=UTC)),
        ("?range=24h", 24, 3600, datetime(2025, 12, 31, 13, tzinfo=UTC)),
        ("?range=7d", 28, 21600, datetime(2025, 12, 25, 18, tzinfo=UTC)),
    ],
)
def test_empty_project_zero_filled(
    client: TestClient,
    db_engine: AsyncEngine,
    query: str,
    n: int,
    size: int,
    start: datetime,
) -> None:
    asyncio.run(_seed(db_engine, []))
    body = _ok(client, query)
    step = timedelta(seconds=size)
    expected_t = [start + step * i for i in range(n)]
    assert body["range"] == ("7d" if "7d" in query else "24h")
    assert body["bucket_seconds"] == size
    assert (_ts(body["start"]), _ts(body["end"])) == (start, start + step * n)
    for series in ("requests", "incidents", "latency"):
        assert [_ts(p["t"]) for p in body[series]] == expected_t
    assert {p["count"] for p in body["requests"] + body["incidents"]} == {0}
    assert all(
        p == {"t": p["t"], "p50": None, "p95": None, "count": 0}
        for p in body["latency"]
    )
    assert body["latency_overall"]["count"] == 0
    assert body["latency_overall"]["p50"] is body["latency_overall"]["p95"] is None
    assert (body["traces_total"], body["incidents_total"]) == (0, 0)
    assert body["traces_with_incident"] == 0
    assert body["status_classes"] == ZERO_CLASSES
    assert body["verdicts"] == {"VERIFIED": 0, "NOT_VERIFIED": 0, "INCONCLUSIVE": 0}


def test_counts_24h(seeded: TestClient) -> None:
    body = _ok(seeded)
    assert _counts(body["requests"]) == {at(9): 1, at(11): 2, at(12): 1}
    assert _counts(body["incidents"]) == {at(9): 1, at(11): 1}
    assert (body["traces_total"], body["incidents_total"]) == (4, 2)
    assert body["traces_with_incident"] == 2
    # T3 has no recorded status: counted under 'none', not as a success.
    assert body["status_classes"] == {
        **ZERO_CLASSES,
        "2xx": 1,
        "4xx": 1,
        "5xx": 1,
        "none": 1,
    }
    assert body["verdicts"] == {"VERIFIED": 2, "NOT_VERIFIED": 0, "INCONCLUSIVE": 1}


def test_counts_7d_include_rows_older_than_24h(seeded: TestClient) -> None:
    body = _ok(seeded, "?range=7d")
    day31 = datetime(2025, 12, 31, 12, tzinfo=UTC)
    assert _counts(body["requests"]) == {day31: 1, at(6): 3, at(12): 1}
    assert _counts(body["incidents"]) == {day31: 1, at(6): 2}
    assert (body["traces_total"], body["incidents_total"]) == (5, 3)
    assert body["traces_with_incident"] == 3
    assert body["status_classes"]["2xx"] == 2
    assert body["verdicts"] == {"VERIFIED": 2, "NOT_VERIFIED": 1, "INCONCLUSIVE": 1}
    assert body["latency_overall"]["count"] == 6  # the OLD 5000 ms sample joins


def test_latency_percentiles(seeded: TestClient) -> None:
    body = _ok(seeded)
    by_t = {_ts(p["t"]): p for p in body["latency"]}
    # Hand-computed continuous percentiles (linear interpolation):
    # [10,20,30,40]: p50 = 25, p95 at rank 2.85 = 30 + 0.85 * 10 = 38.5
    assert by_t[at(11)]["count"] == 4
    assert by_t[at(11)]["p50"] == pytest.approx(25.0)
    assert by_t[at(11)]["p95"] == pytest.approx(38.5)
    assert (by_t[at(10)]["p50"], by_t[at(10)]["p95"], by_t[at(10)]["count"]) == (
        pytest.approx(100.0),
        pytest.approx(100.0),
        1,
    )
    assert by_t[at(9)] == {"t": by_t[at(9)]["t"], "p50": None, "p95": None, "count": 0}
    # [10,20,30,40,100]: p50 = 30, p95 at rank 3.8 = 40 + 0.8 * 60 = 88
    overall = body["latency_overall"]
    assert overall["count"] == 5
    assert overall["p50"] == pytest.approx(30.0)
    assert overall["p95"] == pytest.approx(88.0)


def test_project_isolation(seeded: TestClient) -> None:
    body = _ok(seeded, key=B_READ)
    assert _counts(body["requests"]) == {at(11): 1}
    assert (body["traces_total"], body["incidents_total"]) == (1, 1)
    assert body["status_classes"] == {**ZERO_CLASSES, "2xx": 1}
    assert body["latency_overall"]["count"] == 0
    assert body["verdicts"] == {"VERIFIED": 0, "NOT_VERIFIED": 1, "INCONCLUSIVE": 0}


US = timedelta(microseconds=1)


@pytest.mark.parametrize("query", ["", "?range=7d"])
def test_now_counted_future_excluded(
    client: TestClient, db_engine: AsyncEngine, query: str
) -> None:
    """business-invariant-engine R8.1, 9.4: a stamp at now counts, now+1µs does not."""
    soon = FIXED_NOW + US
    rows: list[TraceRow] = [
        (T1, A, FIXED_NOW, 500, FIXED_NOW),
        (T2, A, soon, 500, soon),
    ]
    latency = [(FIXED_NOW, {"duration_ms": 7}, "request_end")] + [
        (soon, {"duration_ms": 9}, "request_end")
    ]
    verdicts = [(A, "VERIFIED", FIXED_NOW), (A, "NOT_VERIFIED", soon)]
    asyncio.run(_seed(db_engine, rows, latency, verdicts))
    body = _ok(client, query)
    last = _ts(body["requests"][-1]["t"])
    assert _counts(body["requests"]) == {last: 1}
    assert _counts(body["incidents"]) == {last: 1}
    assert (body["traces_total"], body["incidents_total"]) == (1, 1)
    assert body["traces_with_incident"] == 1
    assert body["status_classes"] == {**ZERO_CLASSES, "5xx": 1}
    assert body["latency"][-1]["count"] == 1
    assert body["latency_overall"] == {
        "t": body["start"],
        "p50": pytest.approx(7.0),
        "p95": pytest.approx(7.0),
        "count": 1,
    }
    assert body["verdicts"] == {"VERIFIED": 1, "NOT_VERIFIED": 0, "INCONCLUSIVE": 0}
    assert _ts(body["end"]) > soon  # the excluded rows were inside the old window


@pytest.mark.parametrize(
    ("query", "field"),
    [
        ("?range=30d", "range"),
        ("?range=", "range"),
        ("?range=24H", "range"),
        ("?colour=SEEDED-SECRET-1", "colour"),
        ("?range=24h&limit=5", "limit"),
    ],
)
def test_bad_query_422(seeded: TestClient, query: str, field: str) -> None:
    r = _get(seeded, query)
    assert r.status_code == 422
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert [(d["event_index"], d["field"]) for d in err["details"]] == [(None, field)]
    assert "SEEDED" not in r.text and "30d" not in r.text


@pytest.mark.parametrize("key", [None, A_KEY], ids=["missing", "ingestion-key"])
def test_401(seeded: TestClient, key: str | None) -> None:
    headers = {} if key is None else {"Authorization": "Bearer " + key}
    r = seeded.get(PATH, headers=headers)
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"
    assert A_KEY not in r.text


_PROP = settings(
    deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture]
)
# Offsets from FIXED_NOW in seconds: ~8 days back to 1 h ahead (beyond both ranges).
offsets = st.integers(-8 * 86400, 3600)
statuses = st.none() | st.integers(100, 599)
trace_sets = st.lists(st.tuples(offsets, statuses), max_size=12)


def _rows(specs: list[tuple[int, int | None]]) -> list[TraceRow]:
    return [
        (UUID(int=0x5000 + i), A, FIXED_NOW + timedelta(seconds=off), status, None)
        for i, (off, status) in enumerate(specs)
    ]


# Feature: visual-redesign, Property 1: Buckets are complete, ordered and zero-filled
# **Validates: Requirements 1.1, 1.6**
@_PROP
@given(rng=st.sampled_from(["24h", "7d"]), specs=trace_sets)
def test_prop_buckets_complete_ordered_zero_filled(
    client: TestClient,
    db_engine: AsyncEngine,
    rng: str,
    specs: list[tuple[int, int | None]],
) -> None:
    rows = _rows(specs)
    asyncio.run(_seed(db_engine, rows))
    body = _ok(client, "?range=" + rng)
    n, size = (24, 3600) if rng == "24h" else (28, 21600)
    ts = [_ts(p["t"]) for p in body["requests"]]
    assert len(ts) == n
    assert all(int(t.timestamp()) % size == 0 for t in ts)
    # n distinct aligned, ascending starts spanning (n-1) buckets: no gaps.
    assert sorted(set(ts)) == ts and ts[-1] - ts[0] == timedelta(seconds=size * (n - 1))
    assert ts[0] <= FIXED_NOW < ts[-1] + timedelta(seconds=size)
    expected = dict.fromkeys(ts, 0)
    for _, _, last, _, _ in rows:
        floor = datetime.fromtimestamp(last.timestamp() // size * size, UTC)
        # outside the window or after now: excluded (R1.6, business-invariant R8)
        if floor in expected and last <= FIXED_NOW:
            expected[floor] += 1
    assert {_ts(p["t"]): p["count"] for p in body["requests"]} == expected
    assert body["traces_total"] == sum(expected.values())


# Feature: visual-redesign, Property 2: Status classes partition traces
# **Validates: Requirements 1.3**
@_PROP
# Counted stamps lie in [13:00 the day before, FIXED_NOW]; later ones are excluded.
@given(specs=st.lists(st.tuples(st.integers(-23 * 3600, 0), statuses), max_size=12))
def test_prop_status_classes_partition(
    client: TestClient,
    db_engine: AsyncEngine,
    specs: list[tuple[int, int | None]],
) -> None:
    asyncio.run(_seed(db_engine, _rows(specs)))
    body = _ok(client)
    classes = body["status_classes"]
    assert sum(classes.values()) == body["traces_total"] == len(specs)
    expected = dict(ZERO_CLASSES)
    for _, status in specs:
        expected["none" if status is None else f"{status // 100}xx"] += 1
    assert classes == expected


# Feature: visual-redesign, Property 3: Range validation is total
# **Validates: Requirements 1.7**
@_PROP
@given(
    rng=st.none()
    | st.sampled_from(["24h", "7d"])
    | st.text(st.characters(exclude_categories=("Cs",)), max_size=8),
    extra=st.none() | st.from_regex(r"[a-z_]{1,12}", fullmatch=True),
)
def test_prop_range_validation_total(
    seeded: TestClient, rng: str | None, extra: str | None
) -> None:
    params = {} if rng is None else {"range": rng}
    if extra is not None and extra != "range":
        params[extra] = "1"
    r = seeded.get(PATH, params=params, headers={"Authorization": "Bearer " + A_READ})
    valid = rng in (None, "24h", "7d") and len(params) == (0 if rng is None else 1)
    assert r.status_code == (200 if valid else 422), (params, r.text)
    if valid:
        assert r.json()["range"] == (rng or "24h")
    else:
        assert r.json()["error"]["code"] == "validation_error"
