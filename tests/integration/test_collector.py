"""Collector boundary tests: auth (R10.5, R11.3, R11.8), size (R11.4), rate
limit (R11.5) and a batch happy path. The full ingestion suite is task 8.6.
"""

import asyncio
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from api.clock import Clock
from api.keys import hash_key
from api.limits import MAX_BODY_BYTES
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

FIXED_NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)  # conftest.FixedClock default

TEST_KEY = "bbk_test_0000000000000000000000000000000000000000000"
UNKNOWN_KEY = "bbk_unknown_SEEDED-SECRET-1_000000000000000000000000"
SECRET = "SEEDED-SECRET-3"  # noqa: S105 - planted to prove it is never stored
BATCH = "/api/v1/events/batch"
TRACE = "00000000-0000-0000-0000-0000000000aa"


@dataclass
class Collector:
    client: TestClient
    project_id: UUID
    engine: AsyncEngine


def _scalar(engine: AsyncEngine, sql: str) -> object:
    async def q() -> object:
        async with engine.connect() as conn:
            return (await conn.execute(text(sql))).scalar_one()

    return asyncio.run(q())


def _rows(engine: AsyncEngine, sql: str) -> list[Any]:
    async def q() -> list[Any]:
        async with engine.connect() as conn:
            return list((await conn.execute(text(sql))).all())

    return asyncio.run(q())


@pytest.fixture
def collector(
    db_engine: AsyncEngine,
    db_url: str,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Collector]:
    """Real app with a bootstrapped project."""
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", TEST_KEY)
    with TestClient(create_app(clock=clock)) as client:
        pid = _scalar(db_engine, "SELECT id FROM projects")
        assert isinstance(pid, UUID)
        yield Collector(client, pid, db_engine)


def _row_counts(engine: AsyncEngine) -> tuple[object, object]:
    return (
        _scalar(engine, "SELECT count(*) FROM events"),
        _scalar(engine, "SELECT count(*) FROM traces"),
    )


def _event(n: int, **overrides: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": f"00000000-0000-0000-0000-0000000000e{n}",
        "trace_id": TRACE,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": "domain_event",
        "operation": "checkout",
        "safe_payload": {},
    }
    ev.update(overrides)
    return ev


@pytest.mark.parametrize("auth", ["Bearer " + TEST_KEY, "bearer " + TEST_KEY])
def test_batch_happy_path(collector: Collector, auth: str) -> None:
    payload = {"amount": 150_000, "nested": [{"api_key": SECRET, "ok": True}]}
    body = {
        "events": [
            _event(1, type="request_start", operation="POST /checkout"),
            _event(2, safe_payload=payload, missing_fields=["pre.balance"]),
            _event(2, safe_payload={"amount": 1}),  # intra-batch repeat
        ]
    }
    r = collector.client.post(BATCH, json=body, headers={"Authorization": auth})
    assert r.status_code == 202, r.text
    assert r.json() == {"accepted": 2, "duplicates": 1}

    rows = _rows(
        collector.engine,
        "SELECT project_id, sequence, safe_payload, missing_fields, received_at "
        "FROM events ORDER BY sequence",
    )
    assert [row.sequence for row in rows] == [1, 2]
    assert all(row.project_id == collector.project_id for row in rows)
    assert all(row.received_at == FIXED_NOW for row in rows)
    assert rows[1].safe_payload == {"amount": 150_000, "nested": [{"ok": True}]}
    assert rows[1].missing_fields == ["pre.balance"]
    assert SECRET not in str(rows)

    trace = _rows(collector.engine, "SELECT project_id, started_at FROM traces")
    assert len(trace) == 1 and trace[0].project_id == collector.project_id
    assert trace[0].started_at is not None

    # Re-post: every event is a DB conflict now.
    r = collector.client.post(BATCH, json=body, headers={"Authorization": auth})
    assert r.json() == {"accepted": 0, "duplicates": 3}
    assert _row_counts(collector.engine) == (2, 1)


def test_batch_invalid_json_422(collector: Collector) -> None:
    r = collector.client.post(
        BATCH,
        content=b'{"events": [' + SECRET.encode(),
        headers={"Authorization": "Bearer " + TEST_KEY},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert SECRET not in r.text
    assert _row_counts(collector.engine) == (0, 0)


@pytest.mark.parametrize(
    "auth",
    [None, "Basic xyz", "Bearer", "Bearer   ", "Bearer " + UNKNOWN_KEY],
    ids=["no-header", "basic", "bearer-empty", "bearer-blank", "unknown-key"],
)
def test_auth_401(
    collector: Collector, auth: str | None, caplog: pytest.LogCaptureFixture
) -> None:
    headers = {} if auth is None else {"Authorization": auth}
    with caplog.at_level(logging.DEBUG):
        r = collector.client.post(BATCH, json={"events": [_event(1)]}, headers=headers)

    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json() == {
        "error": {
            "code": "unauthorized",
            "message": "Missing or invalid project key",
            "details": [],
        }
    }
    assert _row_counts(collector.engine) == (0, 0)

    token = (auth or "").partition(" ")[2].strip()
    if token:
        assert token not in caplog.text and token not in r.text
        assert hash_key(token) not in caplog.text and hash_key(token) not in r.text


def _oversized_body() -> bytes:
    filler = "x" * MAX_BODY_BYTES  # valid JSON, so only the size can reject it
    return b'{"events": [], "pad": "' + filler.encode() + b'"}'


@pytest.mark.parametrize(
    ("chunked", "auth"),
    [(False, "Bearer " + TEST_KEY), (True, "Bearer " + TEST_KEY), (False, None)],
    ids=["content-length", "chunked", "before-auth"],
)
def test_size_413(collector: Collector, chunked: bool, auth: str | None) -> None:
    body = _oversized_body()
    headers = {} if auth is None else {"Authorization": auth}
    if chunked:
        size = 64 * 1024
        chunks = (body[i : i + size] for i in range(0, len(body), size))
        r = collector.client.post(BATCH, content=chunks, headers=headers)
        assert "content-length" not in r.request.headers
    else:
        r = collector.client.post(BATCH, content=body, headers=headers)
        assert int(r.request.headers["content-length"]) > MAX_BODY_BYTES

    assert r.status_code == 413
    assert r.json() == {
        "error": {
            "code": "payload_too_large",
            "message": "Request body exceeds 1 MiB",
            "details": [],
        }
    }
    assert _row_counts(collector.engine) == (0, 0)


def _batch(i: int) -> dict[str, Any]:
    return {"events": [_event(1, event_id=str(UUID(int=i + 1)), sequence=i + 1)]}


def test_rate_limit_429(collector: Collector, clock: Any) -> None:
    headers = {"Authorization": "Bearer " + TEST_KEY}
    for i in range(60):
        r = collector.client.post(BATCH, json=_batch(i), headers=headers)
        assert r.status_code == 202, (i, r.text)
    assert _row_counts(collector.engine) == (60, 1)
    before = _rows(collector.engine, "SELECT * FROM events ORDER BY sequence")

    r = collector.client.post(BATCH, json=_batch(60), headers=headers)
    assert r.status_code == 429
    assert r.headers["retry-after"] == "60"  # fixed clock: oldest hit is `now`
    assert r.json() == {
        "error": {"code": "rate_limited", "message": "Too many batches", "details": []}
    }
    assert _rows(collector.engine, "SELECT * FROM events ORDER BY sequence") == before

    # Auth runs before the limiter: a bad key is 401 even when over the limit.
    bad = collector.client.post(
        BATCH, json=_batch(60), headers={"Authorization": "Bearer " + UNKNOWN_KEY}
    )
    assert bad.status_code == 401

    clock.advance(timedelta(seconds=60))
    r = collector.client.post(BATCH, json=_batch(60), headers=headers)
    assert r.status_code == 202, r.text
    assert _row_counts(collector.engine) == (61, 1)
