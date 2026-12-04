"""Fixed checkout (R2.2, R2.6): debit and order insert share one transaction,
and a retry after a lost commit acknowledgement is idempotent on `order_id`."""

from uuid import uuid4

from db import commit, connect, insert_order, order_exists
from failure import CommitAckLost


def checkout(user_id: str, amount: int) -> None:
    order_id = str(uuid4())  # one id per call: a retry finds the committed order
    for attempt in range(2):
        with connect() as conn:
            if order_exists(conn, order_id):
                return
            conn.execute(
                "UPDATE users SET balance = balance - ? WHERE id = ?",
                (amount, user_id),
            )
            insert_order(conn, user_id, amount, order_id)  # raising skips commit
            try:
                commit(conn, attempt)
                return
            except CommitAckLost:
                continue
