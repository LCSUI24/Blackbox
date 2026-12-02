"""Buggy checkout (R1.2, R1.6): the debit commits before the order insert."""

from db import connect, insert_order


def checkout(user_id: str, amount: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ?", (amount, user_id)
        )
        conn.commit()  # the bug: debit is durable before the order exists
    with connect() as conn:
        insert_order(conn, user_id, amount)  # OrderInsertError leaves the debit
        conn.commit()
