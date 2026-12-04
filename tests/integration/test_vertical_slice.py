"""Vertical slice: checkout demo → real SDK sender → HTTP → API → PostgreSQL.

No mocks on the delivery path: the SDK's sync httpx sender talks to a real
uvicorn server on 127.0.0.1 (R1.8, R1.9, R2.8, R8.3, R10.1, R14.2, R15.1).
"""

import asyncio
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import blackbox
import db
import pytest
import uvicorn
from api.main import create_app as create_api
from app import SAFE_FIELDS, create_app
from blackbox import config as sdk_config
from failure import FailureToggle
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import FixedClock

KEY = "bbk_test_0000000000000000000000000000000000000000000"
SECRETS = ("SEEDED-SECRET-1", "SEEDED-SECRET-2", "SEEDED-SECRET-3")


@pytest.fixture
def collector_url(
    db_engine: AsyncEngine, db_url: str, monkeypatch: pytest.MonkeyPatch
) -> Iterator[str]:
    """Real API served by uvicorn in a background thread on a free port."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY)
    config = uvicorn.Config(
        create_api(clock=FixedClock()), host="127.0.0.1", port=0, log_level="warning"
    )
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(200):  # up to 10 s for startup (lifespan + bootstrap)
        if server.started or not thread.is_alive():
            break
        thread.join(0.05)
    assert server.started, "uvicorn did not start"
    port = server.servers[0].sockets[0].getsockname()[1]
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        thread.join(10)


@pytest.fixture
def sdk(collector_url: str, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after the test
    # Long interval: only the explicit flush delivers, so the test is deterministic.
    installed = blackbox.init(
        collector_url, KEY, safe_fields=SAFE_FIELDS, flush_interval_s=60
    )
    try:
        yield installed
    finally:
        assert installed.sender is not None
        installed.sender.stop()


def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.begin() as conn:
            return list((await conn.execute(text(sql))).all())

    return asyncio.run(q())


@pytest.mark.parametrize(("variant", "post"), [("buggy", 350_000), ("fixed", 500_000)])
def test_vertical_slice(
    sdk: Any,
    db_engine: AsyncEngine,
    checkout_db: Path,
    fail_order_insert: FailureToggle,
    variant: str,
    post: int,
) -> None:
    fail_order_insert.enable()
    r = TestClient(create_app(variant)).post(
        "/checkout?token=SEEDED-SECRET-3",
        json={"user_id": db.SEED_USER_ID, "amount": 150_000, "x": "SEEDED-SECRET-2"},
        headers={"X-Api-Key": "SEEDED-SECRET-1"},
    )
    assert r.status_code == 500

    blackbox.flush(timeout=10)
    assert blackbox.get_drop_count() == 0
    assert sdk.queue.drain() == []

    events = _rows(
        db_engine,
        "SELECT trace_id, sequence, type, safe_payload FROM events "
        "ORDER BY sequence, received_at, event_id",
    )
    assert [(e.sequence, e.type) for e in events] == [
        (1, "request_start"),
        (2, "state_snapshot"),
        (3, "request_end"),
    ]
    assert len({e.trace_id for e in events}) == 1
    assert events[1].safe_payload == {
        "pre": {"balance": 500_000, "order_count": 0},
        "post": {"balance": post, "order_count": 0},
        "input": {"amount": 150_000},
    }
    assert events[2].safe_payload["status_code"] == 500
    assert events[2].safe_payload["route"] == "/checkout"

    (trace,) = _rows(db_engine, "SELECT id, completeness, anomalies FROM traces")
    assert (trace.id, trace.completeness, trace.anomalies) == (
        events[0].trace_id,
        "complete",
        [],
    )
    (incident,) = _rows(db_engine, "SELECT trace_id, trigger, status FROM incidents")
    assert (incident.trace_id, incident.trigger, incident.status) == (
        trace.id,
        "http_5xx",
        "OPEN",
    )

    dump = " ".join(
        r[0]
        for table in ("events", "traces", "incidents", "projects")
        for r in _rows(db_engine, f"SELECT row_to_json(t)::text FROM {table} t")  # noqa: S608
    )
    assert KEY not in dump
    for secret in SECRETS:
        assert secret not in dump
