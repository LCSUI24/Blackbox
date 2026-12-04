"""Pytest fixtures for the checkout demo (R3.6). Load with `pytest_plugins`."""

from collections.abc import Iterator
from pathlib import Path

import db
import failure
import pytest


@pytest.fixture
def checkout_db(tmp_path: Path) -> Iterator[Path]:
    """Fresh SQLite file with the seeded user; deleted after the test."""
    previous = db.db_path()
    path = tmp_path / "checkout.sqlite3"
    db.configure(path)
    db.seed_user()
    try:
        yield path
    finally:
        db.configure(previous)
        path.unlink(missing_ok=True)


@pytest.fixture
def fail_order_insert() -> Iterator[failure.FailureToggle]:
    """The global toggle, always disabled on teardown."""
    try:
        yield failure.fail_order_insert
    finally:
        failure.fail_order_insert.disable()


@pytest.fixture
def lose_commit_ack() -> Iterator[failure.FailureToggle]:
    """The global lost-commit-ack toggle, always disabled on teardown."""
    try:
        yield failure.lose_commit_ack
    finally:
        failure.lose_commit_ack.disable()
