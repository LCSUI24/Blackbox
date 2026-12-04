"""Variant selection for the regression test; the test file stays identical."""

import os
from pathlib import Path

import pytest
from app import create_app
from fastapi.testclient import TestClient
from testing import checkout_db, fail_order_insert, lose_commit_ack  # noqa: F401


@pytest.fixture
def client(checkout_db: Path) -> TestClient:  # noqa: F811
    return TestClient(create_app(os.environ["CHECKOUT_VARIANT"]))
