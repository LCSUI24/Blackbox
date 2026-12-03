"""Per-request context, /demo mounting and the demo key guard (R16, R17)."""

import asyncio
import logging
from collections.abc import Iterator
from pathlib import Path
from uuid import UUID

import db
import httpx
import pytest
from app import (
    SAFE_FIELDS,
    capture_slot,
    compose,
    create_app,
    create_app_from_env,
    variant_override,
)
from blackbox import config as sdk_config
from blackbox import init
from blackbox.config import SDK
from failure import FailureToggle, request_override
from fastapi.testclient import TestClient
from starlette.types import ASGIApp

KEY = "bbk_test_0000000000000000000000000000000000000000000"
BODY = {"user_id": db.SEED_USER_ID, "amount": 150_000}


@pytest.fixture(autouse=True)
def _restore_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after each test


@pytest.fixture
def sdk() -> SDK:
    return init(
        "http://localhost:8000", KEY, safe_fields=SAFE_FIELDS, start_sender=False
    )


@pytest.fixture(autouse=True)
def _demo_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in ("CHECKOUT_DEMO_ENABLED", "SDK_COLLECTOR_URL", "SDK_PROJECT_KEY"):
        monkeypatch.delenv(name, raising=False)
    previous = db.db_path()
    yield
    db.configure(previous)  # create_app_from_env may reconfigure the DB


async def _post(app: ASGIApp, path: str) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        return await c.post(path, json=BODY)


def test_override_propagates_through_asgi_transport(checkout_db: Path) -> None:
    app = create_app("buggy")

    async def run() -> tuple[httpx.Response, httpx.Response]:
        fail = request_override.set(True)
        variant = variant_override.set("fixed")
        try:
            first = await _post(app, "/checkout")
        finally:
            variant_override.reset(variant)
            request_override.reset(fail)
        assert (db.read_balance(db.SEED_USER_ID), db.count_orders(db.SEED_USER_ID)) == (
            500_000,
            0,
        )  # fixed outcome, though the app's variant is buggy
        return first, await _post(app, "/checkout")

    first, second = asyncio.run(run())
    assert (first.status_code, first.json()) == (500, {"ok": False})
    assert second.status_code == 200
    assert db.read_balance(db.SEED_USER_ID) == 350_000
    assert db.count_orders(db.SEED_USER_ID) == 1


def test_capture_slot_gets_checkout_trace_id(checkout_db: Path, sdk: SDK) -> None:
    app = create_app("fixed")

    async def run() -> dict[str, UUID | None]:
        slot: dict[str, UUID | None] = {"trace_id": None}
        token = capture_slot.set(slot)
        try:
            assert (await _post(app, "/checkout")).status_code == 200
        finally:
            capture_slot.reset(token)
        return slot

    slot = asyncio.run(run())
    events = sdk.queue.drain()
    assert slot["trace_id"] is not None
    assert {str(e["trace_id"]) for e in events} == {str(slot["trace_id"])}
    assert capture_slot.get() is None


def test_demo_requests_enqueue_no_sdk_events(checkout_db: Path, sdk: SDK) -> None:
    client = TestClient(compose(create_app("buggy")))
    assert client.post("/demo/not-a-route", json={}).status_code == 404
    assert sdk.queue.drain() == []
    assert client.post("/checkout", json=BODY).status_code == 200
    assert [e["type"] for e in sdk.queue.drain()][0] == "request_start"


@pytest.mark.parametrize("path", ["/demo/trigger", "/demo/reset"])
def test_demo_routes_404_when_disabled(
    checkout_db: Path, monkeypatch: pytest.MonkeyPatch, path: str
) -> None:
    monkeypatch.setenv("CHECKOUT_VARIANT", "buggy")
    monkeypatch.setenv("CHECKOUT_DB_PATH", str(checkout_db))
    with TestClient(create_app_from_env()) as client:
        assert client.post(path, json={}).status_code == 404
        assert client.post("/checkout", json=BODY).status_code == 200


@pytest.mark.parametrize(
    ("variant", "balance"), [("buggy", 350_000), ("fixed", 500_000)]
)
def test_outer_app_checkout_unchanged(
    checkout_db: Path, fail_order_insert: FailureToggle, variant: str, balance: int
) -> None:
    with TestClient(compose(create_app(variant))) as client:
        assert client.post("/checkout", json=BODY).status_code == 200
        fail_order_insert.enable()
        r = client.post("/checkout", json=BODY)
    assert (r.status_code, r.json()) == (500, {"ok": False})
    assert db.read_balance(db.SEED_USER_ID) == balance - 150_000
    assert db.count_orders(db.SEED_USER_ID) == 1


@pytest.mark.parametrize("key", [None, "bbr_SEEDED-SECRET-1"])
def test_demo_enabled_refuses_bad_key(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, key: str | None
) -> None:
    monkeypatch.setenv("CHECKOUT_VARIANT", "buggy")
    monkeypatch.setenv("CHECKOUT_DEMO_ENABLED", "true")
    if key is not None:
        monkeypatch.setenv("SDK_PROJECT_KEY", key)
    with caplog.at_level(logging.ERROR), pytest.raises(RuntimeError) as exc:
        create_app_from_env()
    assert "SDK_PROJECT_KEY" in caplog.text
    if key is not None:
        assert key not in caplog.text
        assert key not in str(exc.value)


def test_demo_enabled_with_ingest_key_mounts_demo(
    checkout_db: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CHECKOUT_VARIANT", "buggy")
    monkeypatch.setenv("CHECKOUT_DB_PATH", str(checkout_db))
    monkeypatch.setenv("CHECKOUT_DEMO_ENABLED", "true")
    monkeypatch.setenv("SDK_PROJECT_KEY", KEY)  # no collector URL: SDK stays off
    with TestClient(create_app_from_env()) as client:
        assert client.post("/checkout", json=BODY).status_code == 200
