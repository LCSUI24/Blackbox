"""Reader auth (R1.5, R1.6, R1.7): only the Read_Key reads, it never ingests."""

import asyncio
from collections.abc import Iterator
from typing import Annotated
from uuid import UUID

import pytest
from api.auth import require_reader
from api.clock import Clock
from api.keys import hash_key
from api.main import create_app
from api.tables import projects
from fastapi import Depends
from fastapi.testclient import TestClient
from sqlalchemy import insert, text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests._read_endpoints import LIST_ENDPOINTS, READ_ENDPOINTS

TEST_KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
UNKNOWN_KEY = "bbr_unknown_SEEDED-SECRET-4_000000000000000000000000"
WHOAMI = "/test-only/whoami"


def _client(
    db_url: str, clock: Clock, monkeypatch: pytest.MonkeyPatch, read_key: bool
) -> TestClient:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", TEST_KEY)
    if read_key:
        monkeypatch.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
    else:
        monkeypatch.delenv("BLACKBOX_BOOTSTRAP_READ_KEY", raising=False)
    app = create_app(clock=clock)

    @app.get(WHOAMI)
    async def whoami(pid: Annotated[UUID, Depends(require_reader)]) -> str:
        return str(pid)

    return TestClient(app)


def _scalar(engine: AsyncEngine, sql: str) -> object:
    async def q() -> object:
        async with engine.connect() as conn:
            return (await conn.execute(text(sql))).scalar_one()

    return asyncio.run(q())


@pytest.fixture
def reader(
    db_engine: AsyncEngine,
    db_url: str,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[TestClient]:
    with _client(db_url, clock, monkeypatch, read_key=True) as c:
        yield c


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + key}


@pytest.mark.parametrize(
    "headers",
    [{}, _bearer(UNKNOWN_KEY), _bearer(TEST_KEY)],
    ids=["no-bearer", "unknown", "ingestion-key"],
)
def test_reader_401(reader: TestClient, headers: dict[str, str]) -> None:
    r = reader.get(WHOAMI, headers=headers)
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"
    assert r.json()["error"]["code"] == "unauthorized"
    for key in (TEST_KEY, UNKNOWN_KEY):
        assert key not in r.text


def test_reader_200_with_read_key(reader: TestClient, db_engine: AsyncEngine) -> None:
    r = reader.get(WHOAMI, headers=_bearer(READ_KEY))
    assert r.status_code == 200
    assert r.json() == str(_scalar(db_engine, "SELECT id FROM projects"))


def test_null_read_key_cannot_read(
    db_engine: AsyncEngine,
    db_url: str,
    clock: Clock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    with _client(db_url, clock, monkeypatch, read_key=False) as c:
        assert _scalar(db_engine, "SELECT read_key_hash IS NULL FROM projects")
        for key in (READ_KEY, TEST_KEY):
            assert c.get(WHOAMI, headers=_bearer(key)).status_code == 401


def test_read_key_cannot_ingest(reader: TestClient, db_engine: AsyncEngine) -> None:
    event = {
        "event_id": "00000000-0000-0000-0000-0000000000e1",
        "trace_id": "00000000-0000-0000-0000-0000000000aa",
        "sequence": 1,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": "request_start",
        "operation": "POST /checkout",
        "safe_payload": {},
    }
    r = reader.post(
        "/api/v1/events/batch", json={"events": [event]}, headers=_bearer(READ_KEY)
    )
    assert r.status_code == 401
    assert READ_KEY not in r.text
    assert _scalar(db_engine, "SELECT count(*) FROM events") == 0
    assert _scalar(db_engine, "SELECT count(*) FROM traces") == 0


# CP-1 matrix: project A is bootstrapped with both keys and owns one incident trace.
B_READ_KEY = "bbr_test_b000000000000000000000000000000000000000000"
B_KEY = "bbk_test_b000000000000000000000000000000000000000000"
TRACE = "00000000-0000-0000-0000-0000000000aa"
KEY_KINDS: dict[str, str | None] = {
    "none": None,
    "unknown": UNKNOWN_KEY,
    "own-ingestion": TEST_KEY,
    "own-read": READ_KEY,
    "other-read": B_READ_KEY,
}
COLLECTOR = "/api/v1/events/batch"


def _matrix_event(n: int, type_: str, payload: dict[str, object]) -> dict[str, object]:
    return {
        "event_id": f"00000000-0000-0000-0000-0000000000{n:02d}",
        "trace_id": TRACE,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": "POST /checkout",
        "safe_payload": payload,
    }


@pytest.mark.parametrize("path", [*READ_ENDPOINTS, COLLECTOR])
@pytest.mark.parametrize("kind", list(KEY_KINDS))
def test_key_separation_matrix(
    reader: TestClient, db_engine: AsyncEngine, kind: str, path: str
) -> None:
    end = {"method": "POST", "route": "/checkout", "status_code": 500}
    seed = [_matrix_event(1, "request_start", {}), _matrix_event(2, "request_end", end)]
    r = reader.post(COLLECTOR, json={"events": seed}, headers=_bearer(TEST_KEY))
    assert r.status_code == 202, r.text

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
    key = KEY_KINDS[kind]
    headers = {} if key is None else _bearer(key)

    if path == COLLECTOR:
        event = _matrix_event(3, "domain_event", {})
        r = reader.post(path, json={"events": [event]}, headers=headers)
        expected = 202 if kind == "own-ingestion" else 401
        assert r.status_code == expected, r.text
        stored = _scalar(db_engine, "SELECT count(*) FROM events")
        assert stored == (3 if expected == 202 else 2)
    else:
        incident_id = _scalar(db_engine, "SELECT id FROM incidents")
        url = path.format(incident_id=incident_id, trace_id=TRACE)
        r = reader.get(url, headers=headers)
        if kind == "own-read":
            assert r.status_code == 200, r.text
        elif kind == "other-read":  # authenticated as B; A's resources stay hidden
            assert r.status_code == (200 if path in LIST_ENDPOINTS else 404), r.text
            if path == "/api/v1/overview":
                assert r.json()["project"]["name"] == "b"
        else:
            assert r.status_code == 401, r.text
            assert r.headers["www-authenticate"] == "Bearer"
    for secret in (TEST_KEY, READ_KEY, B_READ_KEY, UNKNOWN_KEY):
        assert secret not in r.text
