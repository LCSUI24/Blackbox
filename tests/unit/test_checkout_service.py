from collections.abc import Callable
from pathlib import Path

import db
import pytest
from buggy.service import checkout as buggy_checkout
from failure import FailureToggle, OrderInsertError
from fixed.service import checkout as fixed_checkout

Checkout = Callable[[str, int], None]


@pytest.mark.parametrize(
    ("checkout", "balance"), [(buggy_checkout, 350_000), (fixed_checkout, 500_000)]
)
def test_failed_insert(
    checkout_db: Path,
    fail_order_insert: FailureToggle,
    checkout: Checkout,
    balance: int,
) -> None:
    fail_order_insert.enable()
    with pytest.raises(OrderInsertError):
        checkout(db.SEED_USER_ID, 150_000)
    assert db.read_balance(db.SEED_USER_ID) == balance
    assert db.count_orders(db.SEED_USER_ID) == 0


@pytest.mark.parametrize("checkout", [buggy_checkout, fixed_checkout])
def test_success(checkout_db: Path, checkout: Checkout) -> None:
    checkout(db.SEED_USER_ID, 150_000)
    assert db.read_balance(db.SEED_USER_ID) == 350_000
    assert db.count_orders(db.SEED_USER_ID) == 1
