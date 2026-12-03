"""CP-6 Project Isolation for the investigation endpoints.

**Validates: Requirements 5.1, 5.2**
"""

# Feature: incident-to-verification, Property 6: CP-6 Project Isolation

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.main import create_app
from api.tables import (
    analyses,
    incidents,
    projects,
    test_artifacts,
    traces,
    verifications,
)
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._db import make_engine, truncate_all
from tests.integration.conftest import FixedClock

A, B = UUID(int=0xA), UUID(int=0xB)
KEYS = {
    A: ("bbk_test_a000000000000000000000000000000000000000000",
        "bbr_test_a000000000000000000000000000000000000000000"),
    B: ("bbk_test_b000000000000000000000000000000000000000000",
        "bbr_test_b000000000000000000000000000000000000000000"),
}  # fmt: skip
NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
UNKNOWN = UUID(int=0xDEADBEEF)
APPROVE = {"invariant_id": "failed_checkout_keeps_balance", "approved": True}
FIXTURE = {"amount": 150_000, "initial_balance": 500_000, "initial_orders": 0}

# (method, path template, json body) for every endpoint of this spec.
INCIDENT_CALLS = [
    ("POST", "/api/v1/incidents/{id}/analysis", None),
    ("GET", "/api/v1/incidents/{id}/investigation", None),
    ("POST", "/api/v1/incidents/{id}/tests", APPROVE),
]
TEST_CALLS = [
    ("GET", "/api/v1/tests/{id}/export", None),
    ("POST", "/api/v1/tests/{id}/verify", None),
]

incident_specs = st.fixed_dictionaries(
    {
        "project": st.sampled_from([A, B]),
        "analyses": st.integers(0, 2),
        # one entry per artifact: the number of its verifications
        "artifacts": st.lists(st.integers(0, 2), max_size=2),
    }
)
# At least one A incident with an artifact, so every endpoint sees an A id.
a_with_test = st.fixed_dictionaries(
    {
        "project": st.just(A),
        "analyses": st.integers(0, 2),
        "artifacts": st.lists(st.integers(0, 2), min_size=1, max_size=2),
    }
)
data_sets = st.tuples(a_with_test, st.lists(incident_specs, max_size=3)).map(
    lambda t: [t[0], *t[1]]
)


@pytest.fixture(scope="module")
def env(
    db_url: str, tmp_path_factory: pytest.TempPathFactory
) -> Iterator[tuple[TestClient, AsyncEngine, Path]]:
    root = tmp_path_factory.mktemp("replay")
    inbox, outbox = root / "inbox", root / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    engine = make_engine(db_url)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BLACKBOX_DATABASE_URL", db_url)
        mp.setenv("BLACKBOX_RETENTION_ENABLED", "false")
        # Replay on, so a leaked verify would reach the job-writing step.
        mp.setenv("BLACKBOX_REPLAY_ENABLED", "true")
        mp.setenv("BLACKBOX_REPLAY_INBOX", str(inbox))
        mp.setenv("BLACKBOX_REPLAY_OUTBOX", str(outbox))
        for name in ("PROJECT_NAME", "PROJECT_KEY", "PROJECT_IS_DEMO", "READ_KEY"):
            mp.delenv("BLACKBOX_BOOTSTRAP_" + name, raising=False)
        for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL"):
            mp.delenv("BLACKBOX_" + name, raising=False)
        with TestClient(create_app(clock=FixedClock(NOW))) as client:
            yield client, engine, inbox
    asyncio.run(engine.dispose())


async def _seed(
    engine: AsyncEngine, specs: list[dict[str, Any]]
) -> dict[UUID, tuple[list[UUID], list[UUID]]]:
    """Insert projects and the generated rows; return (incident ids, test ids)."""
    await truncate_all(engine)
    ids: dict[UUID, tuple[list[UUID], list[UUID]]] = {A: ([], []), B: ([], [])}
    n = 0

    def next_id() -> UUID:
        nonlocal n
        n += 1
        return UUID(int=0x1000 + n)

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
        for spec in specs:
            pid, tid, iid = spec["project"], next_id(), next_id()
            owned = {"project_id": pid, "created_at": NOW}
            await conn.execute(
                insert(traces).values(project_id=pid, id=tid, last_received_at=NOW)
            )
            await conn.execute(
                insert(incidents).values(
                    id=iid,
                    project_id=pid,
                    trace_id=tid,
                    trigger="http_5xx",
                    opened_at=NOW,
                    last_seen_at=NOW,
                )
            )
            ids[pid][0].append(iid)
            for _ in range(spec["analyses"]):
                await conn.execute(
                    insert(analyses).values(
                        **owned,
                        id=next_id(),
                        incident_id=iid,
                        root_cause="Hypothesis: r",
                        confidence="low",
                        source="rules",
                        llm_attempted=False,
                    )
                )
            for n_verifications in spec["artifacts"]:
                aid = next_id()
                await conn.execute(
                    insert(test_artifacts).values(
                        **owned,
                        id=aid,
                        incident_id=iid,
                        adapter="checkout_v1",
                        invariant_id=APPROVE["invariant_id"],
                        fixture=FIXTURE,
                        code="code",
                        test_hash="a" * 64,
                        fixture_hash="b" * 64,
                    )
                )
                ids[pid][1].append(aid)
                for _ in range(n_verifications):
                    await conn.execute(
                        insert(verifications).values(
                            **owned,
                            id=next_id(),
                            test_artifact_id=aid,
                            verdict="VERIFIED",
                            buggy_run={},
                            fixed_run={},
                            started_at=NOW,
                            finished_at=NOW,
                        )
                    )
    return ids


async def _snapshot(engine: AsyncEngine) -> list[list[Any]]:
    async with engine.connect() as conn:
        return [
            [tuple(r) for r in await conn.execute(select(t).order_by(t.c.id))]
            for t in (analyses, test_artifacts, verifications)
        ]


def _call(client: TestClient, key: str, call: tuple[str, str, Any], id_: UUID) -> Any:
    method, tpl, body = call
    r = client.request(
        method,
        tpl.format(id=id_),
        json=body,
        headers={"Authorization": "Bearer " + key},
    )
    return r.status_code, r.json()


@settings(deadline=None)
@given(specs=data_sets)
def test_prop_investigation_isolation(
    env: tuple[TestClient, AsyncEngine, Path], specs: list[dict[str, Any]]
) -> None:
    client, engine, inbox = env
    ids = asyncio.run(_seed(engine, specs))
    a_incidents, a_tests = ids[A]
    b_read = KEYS[B][1]
    # A's test ids are real: A's own key exports them.
    for aid in a_tests:
        r = client.get(
            f"/api/v1/tests/{aid}/export",
            headers={"Authorization": "Bearer " + KEYS[A][1]},
        )
        assert r.status_code == 200
    before = asyncio.run(_snapshot(engine))

    for calls, a_ids in ((INCIDENT_CALLS, a_incidents), (TEST_CALLS, a_tests)):
        for call in calls:
            unknown = _call(client, b_read, call, UNKNOWN)
            assert unknown[0] == 404, unknown
            for id_ in a_ids:
                assert _call(client, b_read, call, id_) == unknown, (call, id_)

    assert asyncio.run(_snapshot(engine)) == before
    assert list(inbox.iterdir()) == []
