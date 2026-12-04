"""Seeded-secret leakage gate (security gate 1), SDK side then API side.

API side (``test_seeded_secret_leakage_api``): forbidden keys at depths 1..16,
in lists and in normalized spellings, posted directly; plus rejected batches
(422/413/401) carrying planted values. None may appear in stored rows, any
response body or header, or any log record.

SDK side:

Secrets are planted on every path that carries user data into the SDK:
- request headers, cookies, query string and JSON body (middleware must not
  read them at all);
- an exception's message, args and the raising frame's locals;
- undeclared operations and undeclared fields (safe-field schema);
- forbidden keys that a developer wrongly declared in the schema, at the top
  level (``record_event``) and one level down (``capture_state`` pre/post);
- forbidden keys nested deep inside an SDK-built payload, via
  ``hooks._emit_structural``, the only path that skips the schema.
None may appear in the queue, the outgoing batch or any log record.
"""

import json
import logging
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import httpx
import pytest
from blackbox import (
    BlackBoxMiddleware,
    capture_state,
    flush,
    hooks,
    init,
    record_event,
    report_invariant_violation,
)
from blackbox import config as sdk_config
from blackbox.config import SDK
from blackbox.sender import BatchSender
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.security.conftest import READ_KEY_A, rows

KEY = "bbk_test_0000000000000000000000000000000000000000000"
URL = "http://localhost:8000"
SEEDED = "SEEDED-SECRET"

SAFE_FIELDS = {
    "checkout": {"amount": "int", "api_key": "str"},  # api_key: wrongly declared
    "balance": {"balance": "int", "password": "str"},  # password: wrongly declared
    "invariant_violation": {"expected": "int"},
}


def _app() -> FastAPI:
    app = FastAPI()

    @app.post("/checkout")
    async def checkout(request: Request) -> dict[str, bool]:
        await request.json()  # body is read by the app, never by the SDK
        record_event(
            "checkout",
            {
                "amount": 150_000,
                "api_key": "SEEDED-SECRET-10",  # declared forbidden key
                "note": "SEEDED-SECRET-11",  # undeclared field
                "nested": {"password": "SEEDED-SECRET-12"},  # undeclared
            },
        )
        record_event("undeclared_op", {"amount": 1, "x": "SEEDED-SECRET-13"})
        capture_state(
            "balance",
            {"balance": 500_000, "password": "SEEDED-SECRET-14"},
            {
                "balance": 350_000,
                "password": "SEEDED-SECRET-15",
                "y": "SEEDED-SECRET-16",
            },
        )
        report_invariant_violation(
            "balance_preserved",
            {"expected": 500_000, "user_token": "SEEDED-SECRET-17"},
        )
        hooks._emit_structural(
            "request_end",
            "POST /checkout",
            {
                "deep": [
                    {"a": {"b": {"db_password": "SEEDED-SECRET-18"}}},
                    {"Access-Token": "SEEDED-SECRET-19", "ok": 1},
                ],
                "session": {"id": "SEEDED-SECRET-20"},
            },
        )
        return {"ok": True}

    @app.get("/boom")
    def boom(card: str = "SEEDED-SECRET-21") -> None:
        local_secret = "SEEDED-SECRET-22"  # noqa: F841, S105 - planted in frame locals
        raise RuntimeError("SEEDED-SECRET-23", card)

    app.add_middleware(BlackBoxMiddleware)
    return app


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[SDK, list[httpx.Request]]]:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after the test
    sdk = init(URL, KEY, safe_fields=SAFE_FIELDS, start_sender=False)
    sent: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(202)

    # Real sender, never started as a thread; flushed synchronously below.
    sdk.sender = BatchSender(sdk.queue, URL, KEY, transport=httpx.MockTransport(record))
    yield sdk, sent
    sdk.sender.stop()


def _send_planted_requests() -> None:
    client = TestClient(_app(), raise_server_exceptions=False)
    client.cookies.set("sid", "SEEDED-SECRET-1")
    headers = {
        "Authorization": "Bearer SEEDED-SECRET-2",
        "X-Api-Key": "SEEDED-SECRET-3",
        "User-Agent": "SEEDED-SECRET-4",
        "Cookie": "session=SEEDED-SECRET-5",
    }
    resp = client.post(
        "/checkout?token=SEEDED-SECRET-6&q=SEEDED-SECRET-7",
        headers=headers,
        json={"password": "SEEDED-SECRET-8", "card_number": "SEEDED-SECRET-9"},
    )
    assert resp.status_code == 200
    assert client.get("/boom?card=SEEDED-SECRET-24", headers=headers).status_code == 500


def test_seeded_secret_leakage_sdk(
    sdk: tuple[SDK, list[httpx.Request]], caplog: pytest.LogCaptureFixture
) -> None:
    sdk_obj, sent = sdk
    caplog.set_level(logging.DEBUG)  # root and every blackbox.* logger
    _send_planted_requests()

    # Queue: inspect without consuming, then flush through the real sender.
    queued: list[dict[str, Any]] = list(sdk_obj.queue._q.queue)
    queue_dump = json.dumps(queued)
    assert SEEDED not in queue_dump
    # The safe data still flowed, so the test is not vacuous.
    types = [e["type"] for e in queued]
    assert types.count("domain_event") == 2  # checkout + invariant_violation
    assert "state_snapshot" in types and "exception" in types
    assert '"amount": 150000' in queue_dump and '"balance": 350000' in queue_dump

    flush()
    assert sent, "expected the outgoing batch to be captured"
    assert sdk_obj.queue.drain() == []
    sent_events = [e for r in sent for e in json.loads(r.content)["events"]]
    assert sent_events == queued
    for r in sent:
        assert SEEDED not in r.content.decode()
        assert r.headers["Authorization"] == f"Bearer {KEY}"
        assert SEEDED not in json.dumps(dict(r.headers))
        assert SEEDED not in str(r.url)

    # TestClient (the simulated end user, not the SDK) logs its own request
    # URLs via httpx; those lines are excluded. The SDK sender's httpx lines stay.
    records = [r for r in caplog.records if "testserver" not in r.getMessage()]
    assert any(r.name.startswith("blackbox") for r in records)  # logs were seen
    for rec in records:
        assert SEEDED not in caplog.handler.format(rec), rec.name
        assert rec.exc_info is None or SEEDED not in repr(rec.exc_info[1])


# --- API side (security gate 1, API side: R10.3, R10.5, R17.2, R17.3) ---

TRACE = "00000000-0000-0000-0000-0000000000a1"
BATCH = "/api/v1/events/batch"
AUTH = {"Authorization": f"Bearer {KEY}"}


def _api_event(seq: int, type_: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=seq)),
        "trace_id": TRACE,
        "sequence": seq,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": "checkout",
        "safe_payload": payload,
    }


def _chain(depth: int, planted: bool) -> dict[str, Any]:
    """Dicts nested 16 deep; each level has a forbidden key and a safe sibling."""
    node: dict[str, Any] = {"level": depth}
    if planted:
        node["password"] = f"SEEDED-SECRET-D{depth}"
    if depth < 16:
        node["next"] = _chain(depth + 1, planted)
    return node


def _list_payload(planted: bool) -> dict[str, Any]:
    def s(n: int) -> dict[str, str]:
        variants = ["Api-Key", "db.password", "X Auth", "Set-Cookie", "SESSION"]
        return {variants[n % 5]: f"SEEDED-SECRET-L{n}"} if planted else {}

    return {
        "items": [
            {"sku": "A1", **s(0)},
            {"sku": "B2", "nested": [{"qty": 2, **s(1)}, [{"note": "ok", **s(2)}]]},
        ],
        "balance": 350_000,
        **s(3),
        **s(4),
    }


def _valid_batch(planted: bool) -> list[dict[str, Any]]:
    def extra(**kv: str) -> dict[str, str]:
        return kv if planted else {}

    return [
        _api_event(
            1, "request_start", {"method": "POST", **extra(cookie="SEEDED-SECRET-V1")}
        ),
        _api_event(2, "domain_event", _chain(1, planted)),
        _api_event(3, "state_snapshot", _list_payload(planted)),
        _api_event(
            4,
            "domain_event",
            {
                "invariant_id": "balance_preserved",
                **extra(user_token="SEEDED-SECRET-V2"),  # noqa: S106 - planted
            },
        ),
        _api_event(
            5,
            "request_end",
            {"status_code": 500, **extra(Authorization="Bearer SEEDED-SECRET-V3")},
        ),
    ]


def _invalid_requests() -> list[tuple[int, bytes, dict[str, str]]]:
    """(expected status, raw body, headers) for rejected requests, all planted."""

    def body(**ev_overrides: Any) -> bytes:
        ev = _api_event(9, "domain_event", {"api_key": "SEEDED-SECRET-X"})
        ev.update(ev_overrides)
        return json.dumps({"events": [ev]}).encode()

    deep: Any = {"token": "SEEDED-SECRET-DEEP"}
    for _ in range(17):
        deep = {"d": deep}
    return [
        (422, body(sequence="SEEDED-SECRET-I1"), AUTH),  # bad type
        (422, body(recorded_at="SEEDED-SECRET-I2"), AUTH),
        (422, body(type="SEEDED-SECRET-I3"), AUTH),  # bad enum
        (422, body(project_id="SEEDED-SECRET-I4"), AUTH),  # client project_id
        (422, body(extra="SEEDED-SECRET-I5"), AUTH),  # extra field
        (422, body(safe_payload={"note": "SEEDED-SECRET-I6\x00"}), AUTH),  # NUL
        (422, body(operation="SEEDED-SECRET-I7\x00"), AUTH),
        (422, body(safe_payload=deep), AUTH),  # depth 17
        (422, body(safe_payload={"blob": "SEEDED-SECRET-I8" * 3000}), AUTH),  # >32 KiB
        (422, b'{"events": [{"password": "SEEDED-SECRET-I9", ', AUTH),  # bad JSON
        (422, b"SEEDED-SECRET-I10", AUTH),
        (413, body(safe_payload={"blob": "SEEDED-SECRET-I11" * 70_000}), AUTH),
        (401, body(), {"Authorization": "Bearer SEEDED-SECRET-I12"}),  # bad key
    ]


def _all_rows_text(engine: AsyncEngine) -> str:
    return "\n".join(
        r[0]
        for table in ("events", "traces", "incidents", "projects")
        for r in rows(engine, f"SELECT row_to_json(t)::text FROM {table} t")  # noqa: S608
    )


def test_seeded_secret_leakage_api(
    sec_client: TestClient,
    sec_engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    responses: list[httpx.Response] = []

    r = sec_client.post(BATCH, json={"events": _valid_batch(True)}, headers=AUTH)
    assert r.status_code == 202, r.text
    assert r.json() == {"accepted": 5, "duplicates": 0}
    responses.append(r)
    stored_after_valid = _all_rows_text(sec_engine)

    for status, raw, headers in _invalid_requests():
        resp = sec_client.post(
            BATCH, content=raw, headers={**headers, "Content-Type": "application/json"}
        )
        assert resp.status_code == status, (status, resp.text)
        assert resp.json()["error"]["code"]  # shared error shape
        responses.append(resp)

    # Stored rows: no planted value anywhere, rejected batches wrote nothing.
    stored = _all_rows_text(sec_engine)
    assert SEEDED not in stored
    assert stored == stored_after_valid

    # Non-vacuous: safe siblings were stored exactly as the unplanted batch.
    by_seq = {
        r.sequence: r.safe_payload
        for r in rows(sec_engine, "SELECT sequence, safe_payload FROM events")
    }
    expected = {i + 1: e["safe_payload"] for i, e in enumerate(_valid_batch(False))}
    assert by_seq == expected
    assert rows(sec_engine, "SELECT count(*) FROM incidents")[0][0] == 1

    for resp in responses:
        assert SEEDED not in resp.text
        assert SEEDED not in json.dumps(dict(resp.headers))

    assert any("redaction removed" in rec.getMessage() for rec in caplog.records)
    for rec in caplog.records:
        assert SEEDED not in caplog.handler.format(rec), rec.name
        assert rec.exc_info is None or SEEDED not in repr(rec.exc_info[1])


# --- business-invariant-engine 5.3: secrets in pre, post and inputs (Req 9.5) ---

INV_SAFE_FIELDS = {
    # api_key / card_number wrongly declared: redaction must still remove them
    "checkout": {"balance": "int", "order_count": "int", "api_key": "str"},
    "checkout.input": {"amount": "int", "card_number": "str"},
}
DEBIT_RULE = {
    "id": "checkout_debits_once",
    "operation": "checkout",
    "when": [
        {
            "op": "==",
            "left": "post.order_count",
            "right": {"add": ["pre.order_count", 1]},
        }
    ],
    "expect": {
        "op": "==",
        "left": "post.balance",
        "right": {"sub": ["pre.balance", "input.amount"]},
    },
}


def _planted_checkout_app() -> FastAPI:
    app = FastAPI()

    @app.post("/checkout")
    def checkout() -> dict[str, bool]:
        capture_state(
            "checkout",
            {
                "balance": 500_000,
                "order_count": 0,
                "api_key": "SEEDED-SECRET-30",
                "note": "SEEDED-SECRET-31",
                "nested": {"password": "SEEDED-SECRET-32"},
            },
            {
                "balance": 200_000,
                "order_count": 1,
                "api_key": "SEEDED-SECRET-33",
                "session": "SEEDED-SECRET-34",
            },
            inputs={
                "amount": 150_000,
                "card_number": "SEEDED-SECRET-35",
                "token": "SEEDED-SECRET-36",
            },
        )
        return {"ok": True}

    app.add_middleware(BlackBoxMiddleware)
    return app


def test_seeded_secret_in_pre_post_inputs(
    sec_client: TestClient,
    sec_engine: AsyncEngine,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.DEBUG)
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after the test
    sdk = init(
        URL,
        KEY,
        safe_fields=INV_SAFE_FIELDS,
        start_sender=False,
        invariants=[DEBIT_RULE],
    )
    assert TestClient(_planted_checkout_app()).post("/checkout").status_code == 200
    events = sdk.queue.drain()
    assert SEEDED not in json.dumps(events)
    snap, res = events[1], events[2]
    assert snap["safe_payload"] == {
        "pre": {"balance": 500_000, "order_count": 0},
        "post": {"balance": 200_000, "order_count": 1},
        "input": {"amount": 150_000},
    }
    assert (res["operation"], res["safe_payload"]["result"]) == (
        "invariant_violation",
        "VIOLATED",
    )

    # API side: the SDK trace, plus a raw batch planting forbidden keys that
    # bypassed the SDK, inside pre, post and input.
    raw = _api_event(
        1,
        "state_snapshot",
        {
            "pre": {"balance": 500_000, "password": "SEEDED-SECRET-37"},
            "post": {"balance": 200_000, "access_token": "SEEDED-SECRET-38"},
            "input": {"amount": 150_000, "api_key": "SEEDED-SECRET-39"},
        },
    )
    responses = [
        sec_client.post(BATCH, json={"events": events}, headers=AUTH),
        sec_client.post(BATCH, json={"events": [raw]}, headers=AUTH),
    ]
    assert [r.status_code for r in responses] == [202, 202]
    stored = _all_rows_text(sec_engine)
    assert SEEDED not in stored
    (raw_row,) = rows(
        sec_engine, "SELECT safe_payload FROM events WHERE event_id = :e", e=UUID(int=1)
    )
    assert raw_row[0] == {
        "pre": {"balance": 500_000},
        "post": {"balance": 200_000},
        "input": {"amount": 150_000},
    }

    read = {"Authorization": f"Bearer {READ_KEY_A}"}
    (incident,) = rows(sec_engine, "SELECT id FROM incidents")
    trace = events[0]["trace_id"]
    for verb, path in [
        ("GET", f"/api/v1/traces/{trace}/events"),
        ("GET", f"/api/v1/traces/{trace}/state"),
        ("GET", f"/api/v1/traces/{TRACE}/state"),
        ("GET", f"/api/v1/incidents/{incident[0]}"),
        ("POST", f"/api/v1/incidents/{incident[0]}/analysis"),
        ("GET", f"/api/v1/incidents/{incident[0]}/investigation"),
    ]:
        r = sec_client.request(verb, path, headers=read)
        assert r.status_code in (200, 201), (path, r.text)
        responses.append(r)
    for resp in responses:
        assert SEEDED not in resp.text
        assert SEEDED not in json.dumps(dict(resp.headers))
    for rec in caplog.records:
        assert SEEDED not in caplog.handler.format(rec), rec.name
        assert rec.exc_info is None or SEEDED not in repr(rec.exc_info[1])
