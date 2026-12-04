import sqlite3
from pathlib import Path

import db
import pytest
from failure import CommitAckLost, FailureToggle, OrderInsertError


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


def _demo_ids() -> list[str]:
    with db.connect() as conn:
        rows = conn.execute("SELECT id FROM demo_users ORDER BY rowid").fetchall()
    return [r[0] for r in rows]


def _seed_with_order() -> None:
    with db.connect() as conn:
        db.insert_order(conn, db.SEED_USER_ID, 150_000)
        conn.execute(
            "UPDATE users SET balance = 350000 WHERE id = ?", (db.SEED_USER_ID,)
        )
        conn.commit()


def test_201st_demo_user_prunes_oldest(checkout_db: Path) -> None:
    _seed_with_order()
    ids = [db.create_demo_user() for _ in range(db.MAX_DEMO_USERS)]
    oldest = ids[0]
    with db.connect() as conn:
        db.insert_order(conn, oldest, 150_000)
        conn.commit()
    assert db.count_orders(oldest) == 1

    newest = db.create_demo_user()

    assert _demo_ids() == [*ids[1:], newest]
    assert db.count_orders(oldest) == 0
    with pytest.raises(LookupError):
        db.read_balance(oldest)
    assert db.read_balance(newest) == 500_000
    # seeded user untouched by pruning
    assert db.read_balance(db.SEED_USER_ID) == 350_000
    assert db.count_orders(db.SEED_USER_ID) == 1


def test_delete_demo_user_refuses_non_demo_users(checkout_db: Path) -> None:
    _seed_with_order()
    demo = db.create_demo_user()
    plain = db.seed_user(balance=123, user_id="00000000-0000-0000-0000-0000000000ff")
    unknown = "00000000-0000-0000-0000-00000000dead"

    for user_id in (db.SEED_USER_ID, plain, unknown):
        assert db.delete_demo_user(user_id) is False

    assert db.read_balance(db.SEED_USER_ID) == 350_000
    assert db.count_orders(db.SEED_USER_ID) == 1
    assert db.read_balance(plain) == 123
    assert _demo_ids() == [demo]

    assert db.delete_demo_user(demo) is True
    assert _demo_ids() == []
    with pytest.raises(LookupError):
        db.read_balance(demo)


def _debit(conn: sqlite3.Connection) -> None:
    conn.execute(
        "UPDATE users SET balance = balance - 1 WHERE id = ?", (db.SEED_USER_ID,)
    )


@pytest.mark.parametrize("repeat", range(5))
def test_commit_loses_ack_only_on_attempt_0_and_write_is_durable(
    checkout_db: Path, lose_commit_ack: FailureToggle, repeat: int
) -> None:
    with db.connect() as conn:  # toggle off: plain commit
        _debit(conn)
        db.commit(conn, 0)
    lose_commit_ack.enable()
    with db.connect() as conn:
        _debit(conn)
        with pytest.raises(CommitAckLost):
            db.commit(conn, 0)
    assert db.read_balance(db.SEED_USER_ID) == 499_998  # durable despite the raise
    with db.connect() as conn:
        _debit(conn)
        db.commit(conn, 1)  # retries never lose the ack
    assert db.read_balance(db.SEED_USER_ID) == 499_997


def test_insert_order_with_id_and_order_exists(checkout_db: Path) -> None:
    order_id = "00000000-0000-0000-0000-0000000000aa"
    with db.connect() as conn:
        assert db.order_exists(conn, order_id) is False
        db.insert_order(conn, db.SEED_USER_ID, 150_000, order_id)
        conn.commit()
    with db.connect() as conn:
        assert db.order_exists(conn, order_id) is True
    assert db.count_orders(db.SEED_USER_ID) == 1
