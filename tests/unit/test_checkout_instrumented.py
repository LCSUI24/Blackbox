"""Checkout demo wired to the SDK emits a full trace on the handled 500 (R1.8, R2.8)."""

from pathlib import Path

import db
import pytest
from app import SAFE_FIELDS, create_app
from blackbox import config as sdk_config
from blackbox import init
from failure import FailureToggle
from fastapi.testclient import TestClient

KEY = "bbk_test_0000000000000000000000000000000000000000000"
BODY = {"user_id": db.SEED_USER_ID, "amount": 150_000}


@pytest.fixture(autouse=True)
def _restore_sdk(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sdk_config, "_sdk", None)  # restored after each test


@pytest.mark.parametrize(("variant", "post"), [("buggy", 350_000), ("fixed", 500_000)])
def test_failed_checkout_trace(
    checkout_db: Path, fail_order_insert: FailureToggle, variant: str, post: int
) -> None:
    sdk = init(
        "http://localhost:8000", KEY, safe_fields=SAFE_FIELDS, start_sender=False
    )
    fail_order_insert.enable()
    r = TestClient(create_app(variant)).post("/checkout", json=BODY)
    assert r.status_code == 500
    assert r.json() == {"ok": False}

    events = sdk.queue.drain()
    assert [e["type"] for e in events] == [
        "request_start",
        "state_snapshot",
        "request_end",
    ]
    assert [e["sequence"] for e in events] == [1, 2, 3]
    assert len({e["trace_id"] for e in events}) == 1
    assert events[1]["safe_payload"] == {
        "pre": {"balance": 500_000, "order_count": 0},
        "post": {"balance": post, "order_count": 0},
    }
    assert events[1]["missing_fields"] == []
    end = events[2]["safe_payload"]
    assert end["status_code"] == 500
    assert end["route"] == "/checkout"
    assert sdk.queue.get_drop_count() == 0
