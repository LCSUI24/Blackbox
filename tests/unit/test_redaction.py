import logging

import pytest
from blackbox.redaction import MAX_DEPTH, DepthExceeded, redact


def _nest(levels: int) -> dict[str, object]:
    obj: dict[str, object] = {"leaf": 1}
    for _ in range(levels - 1):
        obj = {"n": obj}
    return obj


def test_removes_nested_and_list_nested_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    payload = {
        "amount": 150_000,
        "api_key": "SEEDED-SECRET-1",
        "user": {"db password": "SEEDED-SECRET-2", "name": "x"},
        "items": [
            {"Set-Cookie": "SEEDED-SECRET-3", "sku": "a"},
            [{"X.Auth": "SEEDED-SECRET-4"}],
            7,
        ],
        "API-Key": "SEEDED-SECRET-5",
        "access token": "SEEDED-SECRET-6",
    }
    with caplog.at_level(logging.DEBUG, logger="blackbox.redaction"):
        out = redact(payload)
    assert out == {
        "amount": 150_000,
        "user": {"name": "x"},
        "items": [{"sku": "a"}, [{}], 7],
    }
    assert "SEEDED-SECRET" not in caplog.text
    assert "6 key(s)" in caplog.text


def test_keeps_safe_look_alikes() -> None:
    payload = {"keyboard": 1, "monkey": 2, "pinned": 3, "nested": [{"monkey": 4}]}
    assert redact(payload) == payload


def test_does_not_mutate_input() -> None:
    payload = {"a": {"token": "SEEDED-SECRET-1"}}
    redact(payload)
    assert payload == {"a": {"token": "SEEDED-SECRET-1"}}


def test_depth_limit() -> None:
    assert redact(_nest(MAX_DEPTH)) == _nest(MAX_DEPTH)
    with pytest.raises(DepthExceeded):
        redact(_nest(MAX_DEPTH + 1))
