from pathlib import Path

import db
import pytest
from app import create_app, create_app_from_env
from failure import FailureToggle
from fastapi.testclient import TestClient
from pydantic import ValidationError

BODY = {"user_id": db.SEED_USER_ID, "amount": 150_000}


@pytest.mark.parametrize("variant", ["buggy", "fixed"])
def test_checkout_success(checkout_db: Path, variant: str) -> None:
    r = TestClient(create_app(variant)).post("/checkout", json=BODY)
    assert r.status_code == 200
    assert db.count_orders(db.SEED_USER_ID) == 1


@pytest.mark.parametrize(
    ("variant", "balance"), [("buggy", 350_000), ("fixed", 500_000)]
)
def test_checkout_failure_is_handled_500(
    checkout_db: Path, fail_order_insert: FailureToggle, variant: str, balance: int
) -> None:
    fail_order_insert.enable()
    r = TestClient(create_app(variant)).post("/checkout", json=BODY)
    assert r.status_code == 500
    assert r.json() == {"ok": False}
    assert db.read_balance(db.SEED_USER_ID) == balance


@pytest.mark.parametrize(
    "body", [{"user_id": "not-a-uuid", "amount": 1}, {"user_id": db.SEED_USER_ID}]
)
def test_checkout_bad_body_422(checkout_db: Path, body: dict[str, object]) -> None:
    assert (
        TestClient(create_app("buggy")).post("/checkout", json=body).status_code == 422
    )


def test_unknown_variant_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(ValueError):
        create_app("other")
    monkeypatch.setenv("CHECKOUT_VARIANT", "other")
    with pytest.raises(ValidationError):
        create_app_from_env()


def test_from_env_seeds_missing_user(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = db.db_path()
    monkeypatch.setenv("CHECKOUT_VARIANT", "fixed")
    monkeypatch.setenv("CHECKOUT_DB_PATH", str(tmp_path / "env.sqlite3"))
    try:
        with TestClient(create_app_from_env()) as client:  # runs lifespan
            assert db.read_balance(db.SEED_USER_ID) == 500_000
            assert client.post("/checkout", json=BODY).status_code == 200
        with TestClient(create_app_from_env()):  # restart keeps state
            assert db.read_balance(db.SEED_USER_ID) == 350_000
    finally:
        db.configure(previous)
