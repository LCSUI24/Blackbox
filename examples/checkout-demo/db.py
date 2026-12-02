"""SQLite storage for the checkout demo. Never shared with the platform DB (R1.5)."""

import sqlite3
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from failure import OrderInsertError, fail_order_insert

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
"""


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


def insert_order(conn: sqlite3.Connection, user_id: str, amount: int) -> None:
    """INSERT one order on `conn` without committing; the caller commits."""
    if fail_order_insert.is_enabled():
        raise OrderInsertError("order insert failed (fail_order_insert enabled)")
    conn.execute(
        "INSERT INTO orders (id, user_id, amount) VALUES (?, ?, ?)",
        (str(uuid.uuid4()), user_id, amount),
    )
