"""Batch schema validation: 422, shared error shape, no echo (R11.6-8, R17.3)."""

from typing import Any

import pytest
from api.errors import install_error_handlers
from api.schemas.events import EventBatch
from fastapi import FastAPI
from fastapi.testclient import TestClient

SECRET = "SEEDED-SECRET-2"  # noqa: S105 - planted to prove it never comes back
TRACE = "00000000-0000-0000-0000-0000000000aa"


def _event(**overrides: Any) -> dict[str, Any]:
    ev: dict[str, Any] = {
        "event_id": "00000000-0000-0000-0000-0000000000e1",
        "trace_id": TRACE,
        "sequence": 1,
        "recorded_at": "2026-11-01T00:00:00+00:00",
        "type": "domain_event",
        "operation": "checkout.debit",
        "safe_payload": {"amount": 150_000},
    }
    ev.update(overrides)
    return ev


def _nested(levels: int) -> dict[str, Any]:
    d: dict[str, Any] = {"v": SECRET}
    for _ in range(levels - 1):
        d = {"n": d}
    return d


def client() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.post("/api/v1/events/batch", status_code=202)
    async def batch(body: EventBatch) -> dict[str, int]:
        return {"accepted": len(body.events)}

    return TestClient(app)


CASES = [
    (
        "client_project_id",
        {"events": [_event(project_id=SECRET)]},
        {"event_index": 0, "field": "project_id", "reason": "extra_forbidden"},
    ),
    (
        "unknown_field",
        {"events": [_event(), _event(user_email=SECRET)]},
        {"event_index": 1, "field": "user_email", "reason": "extra_forbidden"},
    ),
    (
        "zero_events",
        {"events": []},
        {"event_index": None, "field": "events", "reason": "too_short"},
    ),
    (
        "101_events",
        {"events": [_event(operation=SECRET) for _ in range(101)]},
        {"event_index": None, "field": "events", "reason": "too_long"},
    ),
    (
        "operation_129_chars",
        {"events": [_event(operation="x" * (129 - len(SECRET)) + SECRET)]},
        {"event_index": 0, "field": "operation", "reason": "string_too_long"},
    ),
    (
        "depth_17",
        {"events": [_event(safe_payload=_nested(17))]},
        {"event_index": 0, "field": "safe_payload", "reason": "payload_too_deep"},
    ),
    (
        "payload_33_kib",
        {"events": [_event(safe_payload={"blob": "x" * 33 * 1024 + SECRET})]},
        {"event_index": 0, "field": "safe_payload", "reason": "payload_too_large"},
    ),
    (
        "nul_in_nested_payload_value",
        {"events": [_event(safe_payload={"a": [{"b": SECRET + "\x00"}]})]},
        {"event_index": 0, "field": "safe_payload", "reason": "contains_nul"},
    ),
    (
        "nul_in_payload_key",
        {"events": [_event(safe_payload={SECRET + "\x00": 1})]},
        {"event_index": 0, "field": "safe_payload", "reason": "contains_nul"},
    ),
    (
        "nul_in_operation",
        {"events": [_event(operation=SECRET + "\x00")]},
        {"event_index": 0, "field": "operation", "reason": "contains_nul"},
    ),
    (
        "nul_in_missing_fields",
        {"events": [_event(missing_fields=["ok", SECRET + "\x00"])]},
        {"event_index": 0, "field": "missing_fields", "reason": "contains_nul"},
    ),
    (
        "bad_uuid",
        {"events": [_event(event_id=SECRET)]},
        {"event_index": 0, "field": "event_id", "reason": "uuid_parsing"},
    ),
]


@pytest.mark.parametrize(
    ("body", "expected"), [c[1:] for c in CASES], ids=[c[0] for c in CASES]
)
def test_schema_422(body: dict[str, Any], expected: dict[str, Any]) -> None:
    r = client().post("/api/v1/events/batch", json=body)
    assert r.status_code == 422
    assert SECRET not in r.text
    err = r.json()["error"]
    assert set(err) == {"code", "message", "details"}
    assert err["code"] == "validation_error"
    assert all(set(d) == {"event_index", "field", "reason"} for d in err["details"])
    assert expected in err["details"]


def test_schema_boundaries_accepted() -> None:
    # 16 levels and exactly 128 chars / 100 events are on the allowed side.
    body = {
        "events": [_event(safe_payload=_nested(16), operation="o" * 128)]
        + [_event() for _ in range(99)]
    }
    r = client().post("/api/v1/events/batch", json=body)
    assert r.status_code == 202, r.text


def test_sdk_shaped_event_accepted() -> None:
    r = client().post(
        "/api/v1/events/batch",
        json={
            "events": [
                _event(
                    type="request_start",
                    operation="POST /checkout",
                    missing_fields=["user_agent"],
                    parent_event_id=None,
                )
            ]
        },
    )
    assert r.status_code == 202
    assert r.json() == {"accepted": 1}
