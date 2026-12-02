from pathlib import Path

import db
import pytest
from failure import FailureToggle, OrderInsertError


def test_seed_and_reads(checkout_db: Path) -> None:
    assert checkout_db.exists()
    assert db.read_balance(db.SEED_USER_ID) == 500_000
    assert db.count_orders(db.SEED_USER_ID) == 0


def test_toggle_controls_insert(
    checkout_db: Path, fail_order_insert: FailureToggle
) -> None:
    fail_order_insert.enable()
    assert fail_order_insert.is_enabled()
    for _ in range(3):  # deterministic: every call fails
        with db.connect() as conn, pytest.raises(OrderInsertError):
            db.insert_order(conn, db.SEED_USER_ID, 150_000)
    assert db.count_orders(db.SEED_USER_ID) == 0

    fail_order_insert.disable()  # toggled in-session, no restart
    with db.connect() as conn:
        db.insert_order(conn, db.SEED_USER_ID, 150_000)
        conn.commit()
    assert db.count_orders(db.SEED_USER_ID) == 1


def test_uncommitted_work_rolls_back(checkout_db: Path) -> None:
    with db.connect() as conn:
        conn.execute("UPDATE users SET balance = 0 WHERE id = ?", (db.SEED_USER_ID,))
    assert db.read_balance(db.SEED_USER_ID) == 500_000
