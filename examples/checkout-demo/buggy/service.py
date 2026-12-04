"""Buggy checkout (R1.2, R1.6): the debit commits before the order insert,
and a lost commit acknowledgement retries the debit without idempotency."""

from db import commit, connect, insert_order
from failure import CommitAckLost


def checkout(user_id: str, amount: int) -> None:
    with connect() as conn:
        for attempt in range(2):
            conn.execute(
                "UPDATE users SET balance = balance - ? WHERE id = ?",
                (amount, user_id),
            )
            try:
                commit(conn, attempt)  # the bug: debit is durable before the order
                break
            except CommitAckLost:
                continue  # the bug: the committed debit is applied again
    with connect() as conn:
        insert_order(conn, user_id, amount)  # OrderInsertError leaves the debit
        conn.commit()
