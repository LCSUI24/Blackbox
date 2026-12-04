"""CP-6 Metrics Ground Truth: /overview equals independent SQL (R3.1-3.4).

**Validates: Requirements 3.1, 3.2, 3.3, 3.4**
"""

import asyncio
from collections.abc import Iterator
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
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import truncate_all
from tests.integration.conftest import FixedClock

PROJECTS = [
    (
        UUID(int=0xA),
        "a",
        "bbk_test_a000000000000000000000000000000000000000000",
        "bbr_test_a000000000000000000000000000000000000000000",
    ),
    (
        UUID(int=0xB),
        "b",
        "bbk_test_b000000000000000000000000000000000000000000",
        "bbr_test_b000000000000000000000000000000000000000000",
    ),
]
DAY = timedelta(hours=24)
US = timedelta(microseconds=1)
# Window edges: now-24h and now are inside, one microsecond beyond either is outside.
EDGES = [-DAY - US, -DAY, -DAY + US, -US, timedelta(0), US]
TRIGGERS = ["exception", "http_5xx", "invariant_violation"]
TOP_KEYS = {
    "project",
    "traces_total",
    "incidents_total",
    "events_total",
    "traces_24h",
    "incidents_24h",
    "events_24h",
    "incomplete_traces",
    "incidents_by_trigger",
    "latest_event_at",
}

# Offsets stay inside the 7-day retention window anyway; retention is disabled too.
offsets = st.one_of(
    st.sampled_from(EDGES),
    st.integers(-72 * 3600 * 10**6, 3600 * 10**6).map(
        lambda us: timedelta(microseconds=us)
    ),
)
trace_specs = st.fixed_dictionaries(
    {
        "project": st.integers(0, 1),
        "last_received": offsets,
        "complete": st.booleans(),
        "incident": st.none() | st.tuples(st.sampled_from(TRIGGERS), offsets),
        "events": st.lists(offsets, max_size=3),
    }
)
nows = st.datetimes(
    min_value=datetime(2025, 1, 1),
    max_value=datetime(2030, 1, 1),
    timezones=st.just(UTC),
)


@pytest.fixture(scope="module")
def env(pg_url: str) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BLACKBOX_DATABASE_URL", pg_url)
        mp.setenv("BLACKBOX_RETENTION_ENABLED", "false")
        for name in ("PROJECT_NAME", "PROJECT_KEY", "PROJECT_IS_DEMO", "READ_KEY"):
            mp.delenv("BLACKBOX_BOOTSTRAP_" + name, raising=False)
        yield


async def _seed(
    engine: AsyncEngine, now: datetime, demo: list[bool], specs: list[dict[str, Any]]
) -> None:
    await truncate_all(engine)
    async with engine.begin() as conn:
        for (pid, name, key, rkey), is_demo in zip(PROJECTS, demo, strict=True):
            await conn.execute(
                insert(projects).values(
                    id=pid,
                    name=name,
                    key_hash=hash_key(key),
                    read_key_hash=hash_key(rkey),
                    is_demo=is_demo,
                )
            )
        n = 0
        for t, spec in enumerate(specs):
            pid = PROJECTS[spec["project"]][0]
            tid = UUID(int=0x1000 + t)
            await conn.execute(
                insert(traces).values(
                    project_id=pid,
                    id=tid,
                    last_received_at=now + spec["last_received"],
                    completeness="complete" if spec["complete"] else "incomplete",
                )
            )
            if spec["incident"] is not None:
                trigger, opened = spec["incident"]
                await conn.execute(
                    insert(incidents).values(
                        id=UUID(int=0x2000 + t),
                        project_id=pid,
                        trace_id=tid,
                        trigger=trigger,
                        opened_at=now + opened,
                        last_seen_at=now + opened,
                    )
                )
            for seq, received in enumerate(spec["events"], start=1):
                n += 1
                await conn.execute(
                    insert(events).values(
                        project_id=pid,
                        event_id=UUID(int=0x3000 + n),
                        trace_id=tid,
                        sequence=seq,
                        type="domain_event",
                        operation="op",
                        recorded_at=now + received,
                        received_at=now + received,
                    )
                )


_TRUTH_SQL = """
SELECT
  (SELECT count(*) FROM traces WHERE project_id = :p) AS traces_total,
  (SELECT count(*) FROM incidents WHERE project_id = :p) AS incidents_total,
  (SELECT count(*) FROM events WHERE project_id = :p) AS events_total,
  (SELECT count(*) FROM traces WHERE project_id = :p
     AND last_received_at >= :lo AND last_received_at <= :hi) AS traces_24h,
  (SELECT count(*) FROM incidents WHERE project_id = :p
     AND opened_at >= :lo AND opened_at <= :hi) AS incidents_24h,
  (SELECT count(*) FROM events WHERE project_id = :p
     AND received_at >= :lo AND received_at <= :hi) AS events_24h,
  (SELECT count(*) FROM traces WHERE project_id = :p
     AND completeness = 'incomplete') AS incomplete_traces,
  (SELECT count(*) FROM incidents WHERE project_id = :p
     AND trigger = 'exception') AS exception,
  (SELECT count(*) FROM incidents WHERE project_id = :p
     AND trigger = 'http_5xx') AS http_5xx,
  (SELECT count(*) FROM incidents WHERE project_id = :p
     AND trigger = 'invariant_violation') AS invariant_violation,
  (SELECT max(received_at) FROM events WHERE project_id = :p) AS latest_event_at,
  (SELECT name FROM projects WHERE id = :p) AS name,
  (SELECT is_demo FROM projects WHERE id = :p) AS is_demo
"""


async def _truth(engine: AsyncEngine, pid: UUID, now: datetime) -> dict[str, Any]:
    async with engine.connect() as conn:
        row = await conn.execute(
            text(_TRUTH_SQL), {"p": pid, "lo": now - DAY, "hi": now}
        )
        return dict(row.mappings().one())


@settings(deadline=None)
@given(
    now=nows,
    demo=st.lists(st.booleans(), min_size=2, max_size=2),
    specs=st.lists(trace_specs, max_size=8),
)
def test_prop_overview_matches_sql(
    pg_engine: AsyncEngine,
    env: None,
    now: datetime,
    demo: list[bool],
    specs: list[dict[str, Any]],
) -> None:
    asyncio.run(_seed(pg_engine, now, demo, specs))
    with TestClient(create_app(clock=FixedClock(now))) as client:
        bodies = [
            client.get("/api/v1/overview", headers={"Authorization": "Bearer " + rkey})
            for _, _, _, rkey in PROJECTS
        ]
    for (pid, _, _, _), resp in zip(PROJECTS, bodies, strict=True):
        assert resp.status_code == 200, resp.text
        body = resp.json()
        sql = asyncio.run(_truth(pg_engine, pid, now))
        assert set(body) == TOP_KEYS
        assert body["project"] == {"name": sql["name"], "is_demo": sql["is_demo"]}
        for k in TOP_KEYS - {"project", "incidents_by_trigger", "latest_event_at"}:
            assert body[k] == sql[k], k
        assert body["incidents_by_trigger"] == {t: sql[t] for t in TRIGGERS}
        latest = body["latest_event_at"]
        if sql["latest_event_at"] is None:
            assert latest is None
        else:
            assert datetime.fromisoformat(latest) == sql["latest_event_at"]


def test_overview_window_edges(pg_engine: AsyncEngine, env: None) -> None:
    """Explicit edges: now-24h and now count, one microsecond outside does not."""
    now = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    specs = [
        {"project": 0, "last_received": o, "complete": False,
         "incident": ("http_5xx", o), "events": [o]}
        for o in EDGES
    ]  # fmt: skip
    asyncio.run(_seed(pg_engine, now, [True, False], specs))
    with TestClient(create_app(clock=FixedClock(now))) as client:
        a, b = (
            client.get("/api/v1/overview", headers={"Authorization": "Bearer " + k})
            for _, _, _, k in PROJECTS
        )
    inside = 4  # -24h, -24h+1us, -1us, 0
    body = a.json()
    assert (body["traces_24h"], body["incidents_24h"], body["events_24h"]) == (
        inside,
        inside,
        inside,
    )
    assert body["events_total"] == len(EDGES)
    assert datetime.fromisoformat(body["latest_event_at"]) == now + US
    assert body["project"] == {"name": "a", "is_demo": True}
    assert b.json()["events_total"] == 0
    assert b.json()["latest_event_at"] is None


# --- business-invariant-engine CP-7: Activity excludes the future
# Offsets from now: ~8 days back (beyond both ranges) to 1 h ahead, plus the edges.
activity_offsets = st.one_of(
    st.sampled_from([-US, timedelta(0), US]),
    st.integers(-8 * 86400 * 10**6, 3600 * 10**6).map(
        lambda us: timedelta(microseconds=us)
    ),
)
activity_specs = st.fixed_dictionaries(
    {
        "trace": activity_offsets,
        "incident": st.none() | activity_offsets,
        "ends": st.lists(activity_offsets, max_size=3),
        "verifications": st.lists(activity_offsets, max_size=2),
    }
)


async def _seed_activity(
    engine: AsyncEngine, now: datetime, specs: list[dict[str, Any]]
) -> None:
    await truncate_all(engine)
    pid, name, key, rkey = PROJECTS[0]
    async with engine.begin() as conn:
        await conn.execute(
            insert(projects).values(
                id=pid, name=name, key_hash=hash_key(key), read_key_hash=hash_key(rkey)
            )
        )
        n = 0
        for t, spec in enumerate(specs):
            tid, iid = UUID(int=0x1000 + t), UUID(int=0x2000 + t)
            await conn.execute(
                insert(traces).values(
                    project_id=pid, id=tid, last_received_at=now + spec["trace"]
                )
            )
            for seq, off in enumerate(spec["ends"], start=1):
                n += 1
                await conn.execute(
                    insert(events).values(
                        project_id=pid,
                        event_id=UUID(int=0x3000 + n),
                        trace_id=tid,
                        sequence=seq,
                        type="request_end",
                        operation="POST /checkout",
                        safe_payload={"duration_ms": 5},
                        recorded_at=now + off,
                        received_at=now + off,
                    )
                )
            if spec["incident"] is None:
                continue
            opened = now + spec["incident"]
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
            for v, off in enumerate(spec["verifications"]):
                art = UUID(int=0x4000 + t * 16 + v)
                await conn.execute(
                    insert(test_artifacts).values(
                        project_id=pid,
                        id=art,
                        incident_id=iid,
                        adapter="checkout_v1",
                        invariant_id="failed_checkout_keeps_balance",
                        fixture={},
                        code="",
                        test_hash="a" * 64,
                        fixture_hash="b" * 64,
                        created_at=now + off,
                    )
                )
                await conn.execute(
                    insert(verifications).values(
                        project_id=pid,
                        test_artifact_id=art,
                        verdict="VERIFIED",
                        buggy_run={},
                        fixed_run={},
                        started_at=now + off,
                        finished_at=now + off,
                        created_at=now + off,
                    )
                )


# Feature: business-invariant-engine, Property 7: Activity excludes the future
# **Validates: Requirements 8.1, 8.2, 9.4**
@settings(deadline=None)
@given(
    now=nows,
    rng=st.sampled_from(["24h", "7d"]),
    specs=st.lists(activity_specs, max_size=6),
)
def test_prop_activity_no_future(
    pg_engine: AsyncEngine,
    env: None,
    now: datetime,
    rng: str,
    specs: list[dict[str, Any]],
) -> None:
    asyncio.run(_seed_activity(pg_engine, now, specs))
    with TestClient(create_app(clock=FixedClock(now))) as client:
        r = client.get(
            "/api/v1/overview/activity",
            params={"range": rng},
            headers={"Authorization": "Bearer " + PROJECTS[0][3]},
        )
    assert r.status_code == 200, r.text
    body = r.json()
    n, size = (24, 3600) if rng == "24h" else (28, 21600)
    last = datetime.fromtimestamp(now.timestamp() // size * size, UTC)
    start = last - timedelta(seconds=size * (n - 1))
    assert datetime.fromisoformat(body["start"]) == start

    def inside(off: timedelta) -> bool:
        return start <= now + off <= now

    def count(offs: list[timedelta]) -> int:
        return sum(map(inside, offs))

    with_incident = [s for s in specs if s["incident"] is not None]
    assert body["traces_total"] == count([s["trace"] for s in specs])
    assert sum(p["count"] for p in body["requests"]) == body["traces_total"]
    assert body["incidents_total"] == count([s["incident"] for s in with_incident])
    assert sum(p["count"] for p in body["incidents"]) == body["incidents_total"]
    assert body["latency_overall"]["count"] == count(
        [o for s in specs for o in s["ends"]]
    )
    assert sum(body["verdicts"].values()) == count(
        [o for s in with_incident for o in s["verifications"]]
    )
