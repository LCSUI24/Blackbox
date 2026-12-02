"""Deterministic order-insert failure injection (R3)."""

import threading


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
        return self._flag.is_set()


fail_order_insert = FailureToggle()
