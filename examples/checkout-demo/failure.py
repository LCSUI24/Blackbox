"""Deterministic order-insert failure injection (R3)."""

import threading
from contextvars import ContextVar

# Per-request override: True forces failure, False forces success, None follows
# the global toggle. ContextVar keeps it scoped to one request (R17).
request_override: ContextVar[bool | None] = ContextVar(
    "fail_order_insert_override", default=None
)


class OrderInsertError(Exception):
    """Raised by every order INSERT while fail_order_insert is enabled."""


class FailureToggle:
    def __init__(self) -> None:
        self._flag = threading.Event()  # thread-safe across request threads

    def enable(self) -> None:
        self._flag.set()

    def disable(self) -> None:
        self._flag.clear()

    def is_enabled(self) -> bool:
        override = request_override.get()
        return self._flag.is_set() if override is None else override


fail_order_insert = FailureToggle()
