from collections.abc import Iterator
from datetime import datetime
from typing import Any
from uuid import UUID

import pytest
from blackbox import (
    capture_state,
    get_drop_count,
    hooks,
    init,
    record_event,
    report_invariant_violation,
)
from blackbox import config as sdk_config
from blackbox.config import SDK
from blackbox.context import reset_trace, set_trace

KEY = "bbk_test_0000000000000000000000000000000000000000000"
TRACE = UUID("00000000-0000-0000-0000-0000000000aa")
SCHEMA = {
    "checkout": {"balance": "int", "order_count": "int"},
    "invariant_violation": {"expected": "int"},
}


def _sdk(safe_fields: dict[str, dict[str, str]] | None = None, cap: int = 10) -> SDK:
    return init(
        "http://localhost:8000",
        KEY,
        safe_fields=safe_fields,
        queue_capacity=cap,
        start_sender=False,
    )


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sdk_config, "_sdk", None)


@pytest.fixture
def trace() -> Iterator[None]:
    token = set_trace(TRACE)
    yield
    reset_trace(token)


def _events(sdk: SDK) -> list[dict[str, Any]]:
    return sdk.queue.drain()


def test_no_sdk_returns_none(trace: None) -> None:
    assert record_event("checkout", {"balance": 1}) is None


def test_outside_context_dropped() -> None:
    sdk = _sdk(SCHEMA)
    assert record_event("checkout", {"balance": 1}) is None
    assert capture_state("checkout", {}, {}) is None
    assert report_invariant_violation("inv", {}) is None
    assert get_drop_count() == 3
    assert _events(sdk) == []


def test_undeclared_operation_dropped(trace: None) -> None:
    sdk = _sdk(SCHEMA)
    assert record_event("refund", {"balance": 1}) is None
    assert capture_state("refund", {"balance": 1}, {"balance": 1}) is None
    assert get_drop_count() == 2
    assert _events(sdk) == []


def test_full_queue_dropped(trace: None) -> None:
    sdk = _sdk(SCHEMA, cap=1)
    assert record_event("checkout", {"balance": 1}) is not None
    assert record_event("checkout", {"balance": 2}) is None
    assert get_drop_count() == 1
    assert len(_events(sdk)) == 1


def test_internal_error_returns_none(
    trace: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    _sdk(SCHEMA)

    def boom(_: Any) -> Any:
        raise RuntimeError("SEEDED-SECRET-1")

    monkeypatch.setattr(hooks, "redact", boom)
    assert record_event("checkout", {"balance": 1}) is None
    # non-mapping payload fails inside the schema filter
    assert capture_state("checkout", None, {}) is None  # type: ignore[arg-type]
    assert get_drop_count() == 2


def test_too_deep_payload_dropped(trace: None) -> None:
    sdk = _sdk()
    deep: dict[str, Any] = {}
    for _ in range(20):
        deep = {"a": deep}
    assert hooks._emit_structural("request_end", "GET /x", deep) is None
    assert get_drop_count() == 1
    assert _events(sdk) == []


def test_event_shape_and_parent_carried(trace: None) -> None:
    sdk = _sdk(SCHEMA)
    parent = UUID("00000000-0000-0000-0000-0000000000bb")
    eid = record_event("checkout", {"balance": 5, "password": "x"}, parent)
    (event,) = _events(sdk)
    assert event["event_id"] == str(eid)
    assert event["trace_id"] == str(TRACE)
    assert event["sequence"] == 1
    assert event["type"] == "domain_event"
    assert event["operation"] == "checkout"
    assert event["safe_payload"] == {"balance": 5}
    assert event["missing_fields"] == ["order_count"]
    assert event["parent_event_id"] == str(parent)
    assert datetime.fromisoformat(event["recorded_at"]).utcoffset().total_seconds() == 0


def test_capture_state_missing_field_paths(trace: None) -> None:
    sdk = _sdk(SCHEMA)
    capture_state(
        "checkout",
        pre={"balance": 500_000, "order_count": 0, "user_id": "u"},
        post={"balance": True, "order_count": 0},
    )
    (event,) = _events(sdk)
    assert event["type"] == "state_snapshot"
    assert event["safe_payload"] == {
        "pre": {"balance": 500_000, "order_count": 0},
        "post": {"order_count": 0},
    }
    assert event["missing_fields"] == ["post.balance"]


def test_invariant_violation_keeps_id_and_filters_details(trace: None) -> None:
    sdk = _sdk(SCHEMA)
    report_invariant_violation("balance_preserved", {"expected": 1, "token": "t"})
    (event,) = _events(sdk)
    assert event["operation"] == "invariant_violation"
    assert event["safe_payload"] == {"invariant_id": "balance_preserved", "expected": 1}


def test_invariant_violation_without_schema_keeps_id(trace: None) -> None:
    sdk = _sdk()
    assert report_invariant_violation("inv", {"expected": 1}) is not None
    (event,) = _events(sdk)
    assert event["safe_payload"] == {"invariant_id": "inv"}


def test_empty_schema_drops_hooks_but_not_middleware_events(trace: None) -> None:
    sdk = _sdk()
    assert hooks._emit_structural("request_start", "POST /checkout", {}) is not None
    assert record_event("checkout", {"balance": 1}) is None
    assert capture_state("checkout", {}, {}) is None
    end = {"route": "/checkout", "status_code": 500, "session": "s"}
    assert hooks._emit_structural("request_end", "POST /checkout", end) is not None
    events = _events(sdk)
    assert [e["type"] for e in events] == ["request_start", "request_end"]
    assert [e["sequence"] for e in events] == [1, 2]  # dropped hooks leave no gap
    assert events[1]["safe_payload"] == {"route": "/checkout", "status_code": 500}
    assert get_drop_count() == 2
