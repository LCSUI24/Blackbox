"""Deterministic failure injection: order-insert failure (R3), lost commit ack."""

import threading
from contextvars import ContextVar

# Per-request override: True forces failure, False forces success, None follows
# the global toggle. ContextVar keeps it scoped to one request (R17).
request_override: ContextVar[bool | None] = ContextVar(
    "fail_order_insert_override", default=None
)
ack_override: ContextVar[bool | None] = ContextVar(
    "lose_commit_ack_override", default=None
)


class OrderInsertError(Exception):
    """Raised by every order INSERT while fail_order_insert is enabled."""


class CommitAckLost(Exception):  # noqa: N818  # name fixed by the design
    """Raised after a durable commit while lose_commit_ack is enabled."""


class FailureToggle:
    def __init__(self, override: ContextVar[bool | None]) -> None:
        self._flag = threading.Event()  # thread-safe across request threads
        self._override = override

    def enable(self) -> None:
        self._flag.set()

    def disable(self) -> None:
        self._flag.clear()

    def is_enabled(self) -> bool:
        override = self._override.get()
        return self._flag.is_set() if override is None else override


fail_order_insert = FailureToggle(request_override)
lose_commit_ack = FailureToggle(ack_override)
