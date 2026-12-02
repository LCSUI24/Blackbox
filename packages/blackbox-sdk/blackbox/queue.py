"""Bounded, non-blocking in-process event buffer with a drop counter."""

import queue
import threading
from typing import Any

DEFAULT_CAPACITY = 1000


class EventQueue:
    """Holds events until the batch sender drains them; never blocks callers."""

    def __init__(self, capacity: int = DEFAULT_CAPACITY) -> None:
        """Create a queue.

        Args:
            capacity: Maximum number of buffered events (default 1,000).
        """
        self._q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=capacity)
        self._drops = 0
        self._lock = threading.Lock()

    def enqueue(self, event: dict[str, Any]) -> bool:
        """Add an event without blocking.

        Args:
            event: Serialized event dict.

        Returns:
            ``True`` if queued; ``False`` if the queue was full and the event
            was dropped and counted.
        """
        try:
            self._q.put_nowait(event)
        except queue.Full:
            self.count_drop()
            return False
        return True

    def drain(self, max_items: int = 100) -> list[dict[str, Any]]:
        """Remove and return up to ``max_items`` events without blocking.

        Args:
            max_items: Upper bound on returned events (batch limit is 100).

        Returns:
            The drained events in FIFO order; empty if none are queued.
        """
        out: list[dict[str, Any]] = []
        while len(out) < max_items:
            try:
                out.append(self._q.get_nowait())
            except queue.Empty:
                break
        return out

    def count_drop(self, n: int = 1) -> None:
        """Add ``n`` discarded events to the drop counter.

        Args:
            n: Number of events dropped.
        """
        with self._lock:
            self._drops += n

    def get_drop_count(self) -> int:
        """Return the number of events dropped so far.

        Returns:
            Current drop counter value.
        """
        with self._lock:
            return self._drops
