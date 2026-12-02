"""Fixed checkout (R2.2, R2.6): debit and order insert share one transaction."""

from db import connect, insert_order


def checkout(user_id: str, amount: int) -> None:
    with connect() as conn:
        conn.execute(
            "UPDATE users SET balance = balance - ? WHERE id = ?", (amount, user_id)
        )
        insert_order(conn, user_id, amount)  # raising here skips commit: rollback
        conn.commit()
