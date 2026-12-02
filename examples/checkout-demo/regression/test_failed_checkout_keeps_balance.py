"""Regression test (R18.3): identical for both variants, fails on buggy."""

import db
from failure import FailureToggle
from fastapi.testclient import TestClient


def test_failed_checkout_keeps_balance(
    client: TestClient, fail_order_insert: FailureToggle
) -> None:
    fail_order_insert.enable()
    response = client.post(
        "/checkout", json={"user_id": db.SEED_USER_ID, "amount": 150_000}
    )
    assert response.status_code == 500
    assert db.read_balance(db.SEED_USER_ID) == 500_000
    assert db.count_orders(db.SEED_USER_ID) == 0
