"""Per-request trace context: one trace_id and one 1..N sequence per request."""

from __future__ import annotations

import itertools
import threading
from contextvars import ContextVar, Token
from uuid import UUID


class _TraceState:
    def __init__(self, trace_id: UUID) -> None:
        self.trace_id = trace_id
        self._counter = itertools.count(1)
        # Threadpool hooks of one request share this object via the copied context.
        self._lock = threading.Lock()

    def next_sequence(self) -> int:
        with self._lock:
            return next(self._counter)


_state: ContextVar[_TraceState | None] = ContextVar("blackbox_trace", default=None)


def set_trace(trace_id: UUID) -> Token[_TraceState | None]:
    """Start a trace in the current context.

    :param trace_id: UUID shared by every event of this request.
    :return: token to pass to :func:`reset_trace`.
    """
    return _state.set(_TraceState(trace_id))


def reset_trace(token: Token[_TraceState | None]) -> None:
    """Restore the context that was active before :func:`set_trace`.

    :param token: the token returned by :func:`set_trace`.
    """
    _state.reset(token)


def get_trace_id() -> UUID | None:
    """Return the active trace_id, or ``None`` outside a request."""
    state = _state.get()
    return state.trace_id if state else None


def next_sequence() -> int:
    """Return the next sequence (1, 2, ...) of the active trace.

    :return: the sequence number.
    :raises LookupError: when no trace is active.
    """
    state = _state.get()
    if state is None:
        raise LookupError("no active trace")
    return state.next_sequence()
