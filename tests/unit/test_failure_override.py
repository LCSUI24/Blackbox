"""Tri-state per-request failure override (R17.1, R17.2, R17.4, R17.5)."""

import pytest
from failure import FailureToggle, request_override


@pytest.mark.parametrize(
    ("override", "toggle_on", "expected"),
    [
        (True, False, True),  # 17.1: forced failure with the toggle off
        (False, True, False),  # 17.5: forced success with the toggle on
        (None, True, True),  # 17.2: follows the toggle
        (None, False, False),
    ],
)
def test_override(
    fail_order_insert: FailureToggle,
    override: bool | None,
    toggle_on: bool,
    expected: bool,
) -> None:
    if toggle_on:
        fail_order_insert.enable()
    token = request_override.set(override)
    try:
        assert fail_order_insert.is_enabled() is expected
    finally:
        request_override.reset(token)
    # 17.4: the global toggle is untouched by the override
    assert fail_order_insert.is_enabled() is toggle_on
