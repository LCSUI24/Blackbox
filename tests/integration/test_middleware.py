"""BlackBoxMiddleware against an in-process FastAPI app (no network, no DB)."""

import asyncio
import json
from typing import Any
from uuid import UUID

import pytest
from blackbox import BlackBoxMiddleware, init
from blackbox import config as sdk_config
from blackbox.config import SDK
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

KEY = "bbk_test_0000000000000000000000000000000000000000000"
BOOM = RuntimeError("SEEDED-SECRET-9")  # raised as-is; identity is asserted


def _app() -> FastAPI:
    app = FastAPI()

    @app.get("/users/{user_id}", status_code=201)
    def get_user(user_id: int) -> dict[str, int]:
        return {"id": user_id}

    @app.post("/checkout")
    def checkout() -> JSONResponse:
        return JSONResponse({"error": "order insert failed"}, status_code=500)

    @app.get("/boom")
    def boom() -> None:
        raise BOOM

    app.add_middleware(BlackBoxMiddleware)
    return app


@pytest.fixture
def sdk(monkeypatch: pytest.MonkeyPatch) -> SDK:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after the test
    return init("http://localhost:8000", KEY, start_sender=False)


@pytest.fixture
def client(sdk: SDK) -> TestClient:
    return TestClient(_app(), raise_server_exceptions=True)


def _by_type(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    return {e["type"]: e for e in events}


def test_route_template_recorded(sdk: SDK, client: TestClient) -> None:
    assert client.get("/users/42").status_code == 201
    assert client.get("/nope/42").status_code == 404
    events = sdk.queue.drain()
    ends = [e for e in events if e["type"] == "request_end"]
    assert [e["safe_payload"]["route"] for e in ends] == [
        "/users/{user_id}",
        "<unmatched>",
    ]
    assert [e["operation"] for e in ends] == [
        "GET /users/{user_id}",
        "GET <unmatched>",
    ]
    assert "/users/42" not in json.dumps(events)


def test_request_start_end_and_status_from_send(sdk: SDK, client: TestClient) -> None:
    client.get("/users/7")
    events = sdk.queue.drain()
    assert [e["type"] for e in events] == ["request_start", "request_end"]
    assert [e["sequence"] for e in events] == [1, 2]
    assert len({e["trace_id"] for e in events}) == 1
    UUID(events[0]["trace_id"])
    assert events[0]["operation"] == "GET"
    end = events[1]["safe_payload"]
    assert set(end) == {"method", "route", "status_code", "duration_ms"}
    assert end["method"] == "GET"
    assert end["status_code"] == 201  # non-default status proves it came from send
    assert isinstance(end["duration_ms"], int) and end["duration_ms"] >= 0


def test_separate_requests_get_separate_traces(sdk: SDK, client: TestClient) -> None:
    client.get("/users/1")
    client.get("/users/2")
    starts = [e for e in sdk.queue.drain() if e["type"] == "request_start"]
    assert len({e["trace_id"] for e in starts}) == 2
    assert [e["sequence"] for e in starts] == [1, 1]


def test_handled_500_recorded(sdk: SDK, client: TestClient) -> None:
    resp = client.post("/checkout")
    assert resp.status_code == 500
    assert resp.json() == {"error": "order insert failed"}
    events = sdk.queue.drain()
    assert [e["type"] for e in events] == ["request_start", "request_end"]
    assert events[1]["safe_payload"]["status_code"] == 500
    assert events[1]["safe_payload"]["route"] == "/checkout"


def test_unhandled_exception_emits_and_reraises_same_object(
    sdk: SDK, client: TestClient
) -> None:
    with pytest.raises(RuntimeError) as exc_info:
        client.get("/boom")
    assert exc_info.value is BOOM
    events = sdk.queue.drain()
    assert [e["type"] for e in events] == ["request_start", "exception", "request_end"]
    assert [e["sequence"] for e in events] == [1, 2, 3]
    exc = _by_type(events)["exception"]
    assert exc["operation"] == "GET /boom"
    assert exc["safe_payload"]["exception_type"] == "RuntimeError"
    assert exc["safe_payload"]["function"] == "boom"
    end = _by_type(events)["request_end"]["safe_payload"]
    assert end["status_code"] == 500
    assert end["route"] == "/boom"
    assert "SEEDED-SECRET" not in json.dumps(events)


def test_lifespan_passthrough(sdk: SDK) -> None:
    seen: list[tuple[dict[str, Any], Any, Any]] = []

    async def inner(scope: Any, receive: Any, send: Any) -> None:
        seen.append((scope, receive, send))

    async def receive() -> dict[str, Any]:
        return {"type": "lifespan.startup"}

    async def send(message: Any) -> None:
        pass

    scope = {"type": "lifespan", "asgi": {"version": "3.0"}}
    asyncio.run(BlackBoxMiddleware(inner)(scope, receive, send))
    assert seen == [(scope, receive, send)]
    assert seen[0][0] is scope and seen[0][1] is receive and seen[0][2] is send
    assert sdk.queue.drain() == []


def test_no_header_query_cookie_or_body_captured(sdk: SDK, client: TestClient) -> None:
    client.cookies.set("sid", "SEEDED-SECRET-1")
    client.post(
        "/checkout?token=SEEDED-SECRET-2&q=SEEDED-SECRET-3",
        headers={
            "Authorization": "Bearer SEEDED-SECRET-4",
            "X-Api-Key": "SEEDED-SECRET-5",
            "User-Agent": "SEEDED-SECRET-6",
        },
        json={"password": "SEEDED-SECRET-7", "note": "SEEDED-SECRET-8"},
    )
    events = sdk.queue.drain()
    assert len(events) == 2
    dumped = json.dumps(events)
    assert "SEEDED-SECRET" not in dumped
    assert "testclient" not in dumped  # TestClient's client host
    for e in events:
        assert set(e["safe_payload"]) <= {
            "method",
            "route",
            "status_code",
            "duration_ms",
        }
