"""Regression test for checkout_debits_once: the Debit_Template body with fixed
constants, identical for both variants, fails on buggy at the debit assertion."""

import os

import db
from app import create_app
from fastapi.testclient import TestClient

INITIAL_BALANCE = 500000
AMOUNT = 150000
INITIAL_ORDERS = 0


def test_checkout_debits_once(checkout_db, lose_commit_ack):
    db.seed_user(balance=INITIAL_BALANCE)
    with db.connect() as conn:
        for _ in range(INITIAL_ORDERS):
            db.insert_order(conn, db.SEED_USER_ID, 1)
        conn.commit()
    client = TestClient(create_app(os.environ["CHECKOUT_VARIANT"]))
    lose_commit_ack.enable()
    response = client.post(
        "/checkout", json={"user_id": db.SEED_USER_ID, "amount": AMOUNT}
    )
    assert response.status_code == 200
    assert db.count_orders(db.SEED_USER_ID) == INITIAL_ORDERS + 1
    assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE - AMOUNT
