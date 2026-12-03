"""CP-2 Read Isolation: B's responses ignore A's rows; A's ids are 404 to B.

**Validates: Requirements 1.8, 1.9, 3.1, 4.1, 5.2, 6.1, 7.5, 8.3, 22.2**
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.main import create_app
from api.tables import events, incidents, projects, traces
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import delete, insert
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import truncate_all
from tests._read_endpoints import INCIDENT_ENDPOINTS, LIST_ENDPOINTS, TRACE_ENDPOINTS
from tests.integration.conftest import FixedClock

A, B = UUID(int=0xA), UUID(int=0xB)
KEYS = {
    A: ("bbk_test_a000000000000000000000000000000000000000000",
        "bbr_test_a000000000000000000000000000000000000000000"),
    B: ("bbk_test_b000000000000000000000000000000000000000000",
        "bbr_test_b000000000000000000000000000000000000000000"),
}  # fmt: skip
B_READ = {"Authorization": "Bearer " + KEYS[B][1]}
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
UNKNOWN = UUID(int=0xDEADBEEF)
TRIGGERS = ["exception", "http_5xx", "invariant_violation"]

offsets = st.integers(-30 * 3600, 3600).map(lambda s: timedelta(seconds=s))
event_specs = st.one_of(
    st.tuples(st.just("request_start"), st.just({})),
    st.tuples(st.just("domain_event"), st.just({"amount": 150_000})),
    st.tuples(st.just("exception"), st.just({"exception_type": "ValueError"})),
    st.tuples(
        st.just("request_end"),
        st.fixed_dictionaries(
            {
                "method": st.just("POST"),
                "route": st.just("/checkout"),
                "status_code": st.sampled_from([200, 500, "x"]),
                "duration_ms": st.sampled_from([0, 12, -1]),
            }
        ),
    ),
    st.tuples(
        st.just("state_snapshot"),
        st.fixed_dictionaries(
            {"pre": st.sampled_from([{"balance": 500_000}, "x"])},
            optional={"post": st.just({"balance": 350_000})},
        ),
    ),
)
trace_specs = st.fixed_dictionaries(
    {
        "project": st.sampled_from([A, B]),
        # Trace ids are globally unique (uq_traces_id); event ids overlap below.
        "tid": st.integers(0, 15).map(lambda k: UUID(int=0x1000 + k)),
        "last_received": offsets,
        "complete": st.booleans(),
        "incident": st.none() | st.tuples(st.sampled_from(TRIGGERS), offsets),
        "events": st.lists(
            st.tuples(st.integers(1, 4), event_specs, offsets), max_size=4
        ),
    }
)
data_sets = st.lists(trace_specs, max_size=8, unique_by=lambda s: s["tid"])


@pytest.fixture(scope="module")
def env(pg_url: str) -> Iterator[None]:
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BLACKBOX_DATABASE_URL", pg_url)
        mp.setenv("BLACKBOX_RETENTION_ENABLED", "false")
        for name in ("PROJECT_NAME", "PROJECT_KEY", "PROJECT_IS_DEMO", "READ_KEY"):
            mp.delenv("BLACKBOX_BOOTSTRAP_" + name, raising=False)
        yield


async def _seed(engine: AsyncEngine, specs: list[dict[str, Any]]) -> None:
    await truncate_all(engine)
    async with engine.begin() as conn:
        for pid, (key, rkey) in KEYS.items():
            await conn.execute(
                insert(projects).values(
                    id=pid,
                    name=str(pid),
                    key_hash=hash_key(key),
                    read_key_hash=hash_key(rkey),
                )
            )
        n = dict.fromkeys(KEYS, 0)
        for t, spec in enumerate(specs):
            pid, tid = spec["project"], spec["tid"]
            await conn.execute(
                insert(traces).values(
                    project_id=pid,
                    id=tid,
                    last_received_at=NOW + spec["last_received"],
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
                        opened_at=NOW + opened,
                        last_seen_at=NOW + opened,
                    )
                )
            for seq, (etype, payload), received in spec["events"]:
                n[pid] += 1  # per-project counter: A and B reuse the same event ids
                await conn.execute(
                    insert(events).values(
                        project_id=pid,
                        event_id=UUID(int=0x3000 + n[pid]),
                        trace_id=tid,
                        sequence=seq,
                        type=etype,
                        operation="checkout",
                        safe_payload=payload,
                        recorded_at=NOW + received,
                        received_at=NOW + received,
                    )
                )


async def _delete_project_rows(engine: AsyncEngine, pid: UUID) -> None:
    async with engine.begin() as conn:  # FKs cascade to events and incidents
        await conn.execute(delete(traces).where(traces.c.project_id == pid))


def _get(client: TestClient, path: str) -> tuple[int, Any]:
    r = client.get(path, headers=B_READ)
    return r.status_code, r.json()


def _b_responses(
    client: TestClient, trace_ids: list[UUID], incident_ids: list[UUID]
) -> dict[str, tuple[int, Any]]:
    out = {p: _get(client, p) for p in LIST_ENDPOINTS}
    # Walk every incidents page too, so cursors are covered.
    path: str | None = "/api/v1/incidents?limit=2"
    page = 0
    while path is not None:
        out[f"incidents page {page}"] = resp = _get(client, path)
        cursor = resp[1]["next_cursor"]
        path = f"/api/v1/incidents?limit=2&cursor={cursor}" if cursor else None
        page += 1
    for tid in trace_ids:
        for tpl in TRACE_ENDPOINTS:
            p = tpl.format(trace_id=tid)
            out[p] = _get(client, p)
    for iid in incident_ids:
        for tpl in INCIDENT_ENDPOINTS:
            p = tpl.format(incident_id=iid)
            out[p] = _get(client, p)
    return out


def _ids(specs: list[dict[str, Any]], pid: UUID) -> tuple[list[UUID], list[UUID]]:
    tids = [s["tid"] for s in specs if s["project"] == pid]
    iids = [
        UUID(int=0x2000 + t)
        for t, s in enumerate(specs)
        if s["project"] == pid and s["incident"] is not None
    ]
    return tids, iids


@settings(deadline=None)
@given(specs=data_sets)
def test_prop_read_isolation(
    pg_engine: AsyncEngine, env: None, specs: list[dict[str, Any]]
) -> None:
    asyncio.run(_seed(pg_engine, specs))
    b_tids, b_iids = _ids(specs, B)
    a_tids, a_iids = _ids(specs, A)
    with TestClient(create_app(clock=FixedClock(NOW))) as client:
        with_a = _b_responses(client, b_tids, b_iids)
        assert all(status == 200 for status, _ in with_a.values()), with_a

        # Every A id B cannot own answers exactly like an unknown id (R1.9).
        for tpl in TRACE_ENDPOINTS:
            unknown = _get(client, tpl.format(trace_id=UNKNOWN))
            assert unknown[0] == 404
            for tid in a_tids:
                assert _get(client, tpl.format(trace_id=tid)) == unknown
        for tpl in INCIDENT_ENDPOINTS:
            unknown = _get(client, tpl.format(incident_id=UNKNOWN))
            assert unknown[0] == 404
            for iid in a_iids:
                assert _get(client, tpl.format(incident_id=iid)) == unknown

        asyncio.run(_delete_project_rows(pg_engine, A))
        assert _b_responses(client, b_tids, b_iids) == with_a
