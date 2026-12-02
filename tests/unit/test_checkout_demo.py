"""Characterization tests (R18.1, R18.2, R18.6) and the failure toggle (R3.4, R3.5).

**Property 11: CP-11 Checkout Characterization and Regression**
**Validates: Requirements 1.3, 1.4, 2.3, 2.4, 3.2, 3.4, 3.5, 18.1, 18.2, 18.6**
"""

from pathlib import Path

import db
import pytest
from app import create_app
from failure import FailureToggle
from fastapi.testclient import TestClient

BODY = {"user_id": db.SEED_USER_ID, "amount": 150_000}
REPEATS = range(5)


def _failed_checkout(variant: str, toggle: FailureToggle) -> int:
    toggle.enable()
    return TestClient(create_app(variant)).post("/checkout", json=BODY).status_code


@pytest.mark.parametrize("repeat", REPEATS)
def test_buggy_characterization(
    checkout_db: Path, fail_order_insert: FailureToggle, repeat: int
) -> None:
    assert _failed_checkout("buggy", fail_order_insert) == 500
    assert db.read_balance(db.SEED_USER_ID) == 350_000
    assert db.count_orders(db.SEED_USER_ID) == 0


@pytest.mark.parametrize("repeat", REPEATS)
def test_fixed_characterization(
    checkout_db: Path, fail_order_insert: FailureToggle, repeat: int
) -> None:
    assert _failed_checkout("fixed", fail_order_insert) == 500
    assert db.read_balance(db.SEED_USER_ID) == 500_000
    assert db.count_orders(db.SEED_USER_ID) == 0


@pytest.mark.parametrize("variant", ["buggy", "fixed"])
def test_failure_toggle(
    checkout_db: Path, fail_order_insert: FailureToggle, variant: str
) -> None:
    client = TestClient(create_app(variant))
    fail_order_insert.enable()
    assert client.post("/checkout", json=BODY).status_code == 500
    fail_order_insert.disable()  # same app, same session: no restart
    assert client.post("/checkout", json=BODY).status_code == 200
    assert db.count_orders(db.SEED_USER_ID) == 1
