"""SQLite storage for the checkout demo. Never shared with the platform DB (R1.5)."""

import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from failure import CommitAckLost, OrderInsertError, fail_order_insert, lose_commit_ack

SEED_USER_ID = "00000000-0000-0000-0000-000000000001"

# System temp dir is writable by the non-root container user; tests call configure().
_path = Path(tempfile.gettempdir()) / "checkout-demo.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS users (id TEXT PRIMARY KEY, balance INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id),
    amount INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS demo_users (
    id TEXT PRIMARY KEY REFERENCES users(id),
    created_at TEXT NOT NULL
);
"""

MAX_DEMO_USERS = 200


def configure(path: Path) -> None:
    """Point every later connect() at `path`."""
    global _path
    _path = path


def db_path() -> Path:
    return _path


@contextmanager
def connect() -> Iterator[sqlite3.Connection]:
    """Yield a connection; uncommitted work is rolled back on close."""
    conn = sqlite3.connect(_path)
    try:
        conn.executescript(_SCHEMA)
        yield conn
    finally:
        conn.close()  # close without commit == rollback


def seed_user(balance: int = 500_000, user_id: str = SEED_USER_ID) -> str:
    with connect() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO users (id, balance) VALUES (?, ?)",
            (user_id, balance),
        )
        conn.execute("DELETE FROM orders WHERE user_id = ?", (user_id,))
        conn.commit()
    return user_id


def read_balance(user_id: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT balance FROM users WHERE id = ?", (user_id,)
        ).fetchone()
    if row is None:
        raise LookupError("unknown user")
    return int(row[0])


def count_orders(user_id: str) -> int:
    with connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) FROM orders WHERE user_id = ?", (user_id,)
        ).fetchone()
    return int(row[0])


def insert_order(
    conn: sqlite3.Connection, user_id: str, amount: int, order_id: str | None = None
) -> None:
    """INSERT one order on `conn` without committing; the caller commits."""
    if fail_order_insert.is_enabled():
        raise OrderInsertError("order insert failed (fail_order_insert enabled)")
    conn.execute(
        "INSERT INTO orders (id, user_id, amount) VALUES (?, ?, ?)",
        (order_id or str(uuid.uuid4()), user_id, amount),
    )


def order_exists(conn: sqlite3.Connection, order_id: str) -> bool:
    row = conn.execute("SELECT 1 FROM orders WHERE id = ?", (order_id,)).fetchone()
    return row is not None


def commit(conn: sqlite3.Connection, attempt: int) -> None:
    """Commit; on attempt 0 with lose_commit_ack enabled, lose the acknowledgement.

    The write is durable either way; only the caller's success signal is lost.
    """
    conn.commit()
    if attempt == 0 and lose_commit_ack.is_enabled():
        raise CommitAckLost("commit acknowledgement lost (lose_commit_ack enabled)")


def _delete_users(conn: sqlite3.Connection, ids: list[str]) -> None:
    """Delete Demo_Users `ids` (orders, demo_users, users) without committing."""
    rows = [(i,) for i in ids if i != SEED_USER_ID]  # seeded user is never deletable
    conn.executemany("DELETE FROM orders WHERE user_id = ?", rows)
    conn.executemany("DELETE FROM demo_users WHERE id = ?", rows)
    conn.executemany("DELETE FROM users WHERE id = ?", rows)


def create_demo_user(balance: int = 500_000) -> str:
    """Insert a Demo_User; prune the oldest beyond MAX_DEMO_USERS; one commit."""
    user_id = str(uuid.uuid4())
    created_at = datetime.now(UTC).isoformat()
    with connect() as conn:
        conn.execute(
            "INSERT INTO users (id, balance) VALUES (?, ?)", (user_id, balance)
        )
        conn.execute(
            "INSERT INTO demo_users (id, created_at) VALUES (?, ?)",
            (user_id, created_at),
        )
        # rowid is insertion order, so pruning is deterministic.
        stale = conn.execute(
            "SELECT id FROM demo_users ORDER BY rowid DESC LIMIT -1 OFFSET ?",
            (MAX_DEMO_USERS,),
        ).fetchall()
        _delete_users(conn, [row[0] for row in stale])
        conn.commit()
    return user_id


def delete_demo_user(user_id: str) -> bool:
    """Delete one Demo_User and its orders; False if user_id is not a Demo_User."""
    if user_id == SEED_USER_ID:
        return False
    with connect() as conn:
        found = conn.execute(
            "SELECT 1 FROM demo_users WHERE id = ?", (user_id,)
        ).fetchone()
        if found is None:
            return False
        _delete_users(conn, [user_id])
        conn.commit()
    return True
