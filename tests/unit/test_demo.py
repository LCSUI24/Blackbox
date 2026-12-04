"""/demo/trigger and /demo/reset (R16, R17, R18, R23)."""

import asyncio
from pathlib import Path
from typing import Any

import db
import httpx
import pytest
from app import SAFE_FIELDS, capture_slot, compose, create_app, variant_override
from blackbox import config as sdk_config
from blackbox import init
from blackbox.config import SDK
from demo import create_demo_app
from failure import FailureToggle, request_override
from starlette.types import ASGIApp, Receive, Scope, Send

KEY = "bbk_test_0000000000000000000000000000000000000000000"
FAILURE = {"scenario": "failure", "variant": "buggy"}
SUCCESS = {"scenario": "success", "variant": "fixed"}


@pytest.fixture(autouse=True)
def _restore_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after each test


async def _post(app: ASGIApp, path: str, body: object) -> httpx.Response:
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
        return await c.post(path, json=body)


def _call(path: str, body: object, variant: str = "buggy") -> httpx.Response:
    return asyncio.run(_post(compose(create_app(variant)), path, body))


def _demo_user_count() -> int:
    with db.connect() as conn:
        return int(conn.execute("SELECT COUNT(*) FROM demo_users").fetchone()[0])


def _validation(field: str, reason: str) -> dict[str, Any]:
    detail = {"event_index": None, "field": field, "reason": reason}
    return {
        "error": {
            "code": "validation_error",
            "message": "Request validation failed",
            "details": [detail],
        }
    }


@pytest.mark.parametrize(
    ("path", "body", "field", "reason"),
    [
        (
            "/demo/trigger",
            {**FAILURE, "extra": "SEEDED-SECRET-1"},
            "extra",
            "extra_forbidden",
        ),
        (
            "/demo/trigger",
            {**FAILURE, "password": "SEEDED-SECRET-2"},
            "<redacted>",
            "extra_forbidden",
        ),
        (
            "/demo/trigger",
            {**FAILURE, "api_key": "SEEDED-SECRET-3"},
            "<redacted>",
            "extra_forbidden",
        ),
        (
            "/demo/trigger",
            {**FAILURE, "scenario": "SEEDED-SECRET-4"},
            "scenario",
            "literal_error",
        ),
        ("/demo/trigger", {"scenario": "failure"}, "variant", "missing"),
        (
            "/demo/reset",
            {"session_user_id": "SEEDED-SECRET-5"},
            "session_user_id",
            "uuid_parsing",
        ),
    ],
)
def test_validation_error_body_has_no_input(
    checkout_db: Path, path: str, body: dict[str, str], field: str, reason: str
) -> None:
    r = _call(path, body)
    assert (r.status_code, r.json()) == (422, _validation(field, reason))
    assert "SEEDED-SECRET" not in r.text
    assert _demo_user_count() == 0


def test_concurrent_trigger_is_429_without_new_user(checkout_db: Path) -> None:
    async def run() -> tuple[httpx.Response, httpx.Response, int, int]:
        entered, release = asyncio.Event(), asyncio.Event()
        inner = create_app("fixed")

        async def held(scope: Scope, receive: Receive, send: Send) -> None:
            entered.set()
            await release.wait()
            await inner(scope, receive, send)

        app = create_demo_app(held)
        first = asyncio.create_task(_post(app, "/trigger", FAILURE))
        await entered.wait()
        before = _demo_user_count()
        second = await _post(app, "/trigger", FAILURE)
        after = _demo_user_count()
        release.set()
        return await first, second, before, after

    first, second, before, after = asyncio.run(run())
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "demo_busy"
    assert before == after == 1
    assert first.status_code == 200


def test_trigger_that_raises_clears_context_and_releases_lock(
    checkout_db: Path,
) -> None:
    async def run() -> tuple[list[tuple[object, ...]], httpx.Response]:
        inner = create_app("buggy")
        seen: list[tuple[object, ...]] = []

        async def flaky(scope: Scope, receive: Receive, send: Send) -> None:
            seen.append((request_override.get(), variant_override.get()))
            if len(seen) == 1:
                raise RuntimeError("checkout exploded")
            await inner(scope, receive, send)

        app = create_demo_app(flaky)
        with pytest.raises(RuntimeError):
            await _post(app, "/trigger", {"scenario": "failure", "variant": "fixed"})
        # Same task as the handler, so a missed reset would leak here (R17.3).
        assert (request_override.get(), variant_override.get()) == (None, None)
        assert capture_slot.get() is None
        return seen, await _post(app, "/trigger", SUCCESS)  # 429 if the lock leaked

    seen, second = asyncio.run(run())
    assert seen == [(True, "fixed"), (False, "fixed")]
    assert second.status_code == 200
    assert second.json()["http_status"] == 200


def test_reset_seeded_user_is_404_and_deletes_nothing(checkout_db: Path) -> None:
    assert _call("/demo/trigger", FAILURE).status_code == 200
    r = _call("/demo/reset", {"session_user_id": db.SEED_USER_ID})
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    assert db.read_balance(db.SEED_USER_ID) == 500_000
    assert _demo_user_count() == 1


def test_reset_demo_user_is_204(checkout_db: Path) -> None:
    user_id = _call("/demo/trigger", SUCCESS).json()["session_user_id"]
    r = _call("/demo/reset", {"session_user_id": user_id})
    assert (r.status_code, r.content) == (204, b"")
    assert _demo_user_count() == 0
    with pytest.raises(LookupError):
        db.read_balance(user_id)
    assert db.count_orders(user_id) == 0


def test_triggers_use_separate_demo_users(checkout_db: Path) -> None:
    first = _call("/demo/trigger", FAILURE).json()
    second = _call("/demo/trigger", SUCCESS).json()
    assert first["session_user_id"] != second["session_user_id"]
    assert (first["balance_after"], first["order_count"]) == (350_000, 0)
    assert (second["balance_before"], second["balance_after"]) == (500_000, 350_000)
    assert db.read_balance(first["session_user_id"]) == 350_000  # untouched by #2
    assert db.count_orders(second["session_user_id"]) == 1
    assert db.read_balance(db.SEED_USER_ID) == 500_000


def test_only_inner_checkout_emits_sdk_events(checkout_db: Path) -> None:
    sdk: SDK = init(
        "http://localhost:8000", KEY, safe_fields=SAFE_FIELDS, start_sender=False
    )
    result = _call("/demo/trigger", FAILURE).json()
    events = sdk.queue.drain()
    assert {str(e["trace_id"]) for e in events} == {result["trace_id"]}
    ends = [e for e in events if e["type"] == "request_end"]
    assert [e["safe_payload"]["route"] for e in ends] == ["/checkout"]
    assert (
        _call("/demo/reset", {"session_user_id": result["session_user_id"]}).status_code
        == 204
    )
    assert sdk.queue.drain() == []


def test_success_ignores_enabled_global_toggle(
    checkout_db: Path, fail_order_insert: FailureToggle
) -> None:
    fail_order_insert.enable()
    r = _call("/demo/trigger", {"scenario": "success", "variant": "buggy"})
    assert r.status_code == 200
    body = r.json()
    assert (body["http_status"], body["balance_after"], body["order_count"]) == (
        200,
        350_000,
        1,
    )


# (scenario, variant) -> (http_status, balance_after, order_count)
OUTCOMES = {
    ("success", "buggy"): (200, 350_000, 1),
    ("success", "fixed"): (200, 350_000, 1),
    ("failure", "buggy"): (500, 350_000, 0),
    ("failure", "fixed"): (500, 500_000, 0),
    ("double_charge", "buggy"): (200, 200_000, 1),
    ("double_charge", "fixed"): (200, 350_000, 1),
}


@pytest.mark.parametrize("repeat", range(5))
@pytest.mark.parametrize(("scenario", "variant"), list(OUTCOMES))
def test_trigger_outcomes(
    checkout_db: Path, scenario: str, variant: str, repeat: int
) -> None:
    r = _call("/demo/trigger", {"scenario": scenario, "variant": variant})
    assert r.status_code == 200
    body = r.json()
    assert (body["http_status"], body["balance_after"], body["order_count"]) == (
        OUTCOMES[(scenario, variant)]
    )
    assert body["balance_before"] == 500_000


def test_success_ignores_enabled_global_lost_ack(
    checkout_db: Path, lose_commit_ack: FailureToggle
) -> None:
    lose_commit_ack.enable()
    body = _call("/demo/trigger", {"scenario": "success", "variant": "buggy"}).json()
    assert (body["http_status"], body["balance_after"], body["order_count"]) == (
        200,
        350_000,
        1,
    )
