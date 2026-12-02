"""Background batch sender: drains the event queue and POSTs to the collector.

Runs on its own daemon thread so delivery errors and latency never reach the
request. Logs carry only a status code or error class and an event count,
never payload values or the project key.
"""

import atexit
import logging
import threading
import time
from typing import Any

import httpx

from blackbox.queue import EventQueue

BATCH_PATH = "/api/v1/events/batch"
MAX_BATCH = 100
_log = logging.getLogger("blackbox.sender")


class BatchSender(threading.Thread):
    """Daemon thread that delivers queued events in batches of up to 100."""

    def __init__(
        self,
        queue: EventQueue,
        collector_url: str,
        project_key: str,
        *,
        flush_interval_s: float = 1.0,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        """Create a sender (call ``start()`` to run it in the background).

        Args:
            queue: Event queue to drain.
            collector_url: Collector base URL; ``/api/v1/events/batch`` is appended.
            project_key: Bearer token. Never logged.
            flush_interval_s: Seconds between background flushes (default 1.0).
            transport: Optional httpx transport (tests use ``httpx.MockTransport``).
        """
        super().__init__(name="blackbox-sender", daemon=True)
        self.queue = queue
        self.url = collector_url.rstrip("/") + BATCH_PATH
        self.interval = flush_interval_s
        self._headers = {"Authorization": f"Bearer {project_key}"}
        self._client = httpx.Client(timeout=5.0, transport=transport)
        self._stop_event = threading.Event()
        self._send_lock = threading.Lock()  # flush() waits for an in-flight batch
        atexit.register(self._flush_at_exit)

    def run(self) -> None:
        """Flush every ``flush_interval_s`` until ``stop()`` is called."""
        while not self._stop_event.wait(self.interval):
            self._flush()

    def _flush(self) -> int:
        """Drain up to 100 events and deliver them once (with one retry).

        Returns:
            Number of events drained (sent or dropped); 0 if the queue was empty.
        """
        with self._send_lock:
            events = self.queue.drain(max_items=MAX_BATCH)
            if events:
                self._deliver(events)
            return len(events)

    def _deliver(self, events: list[dict[str, Any]]) -> None:
        n = len(events)
        for attempt in (1, 2):
            try:
                status = self._client.post(
                    self.url, json={"events": events}, headers=self._headers
                ).status_code
            except (httpx.ConnectError, httpx.TimeoutException) as exc:
                if attempt == 1:
                    continue  # one retry on connect error or timeout (R8.4)
                _log.warning("batch dropped: %s, %d events", type(exc).__name__, n)
                break
            except Exception as exc:  # any other failure: drop, never raise
                _log.warning("batch dropped: %s, %d events", type(exc).__name__, n)
                break
            if status < 400:
                return
            if status >= 500 and attempt == 1:
                continue  # one retry on 5xx (R8.4)
            _log.warning("batch dropped: HTTP %d, %d events", status, n)
            break
        self.queue.count_drop(n)

    def flush(self, timeout: float = 5.0) -> None:
        """Synchronously send everything queued, best-effort, until empty or timeout.

        Args:
            timeout: Seconds after which no new batch is started.
        """
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline and self._flush():
            pass

    def stop(self, timeout: float = 2.0) -> None:
        """Stop the background loop, wait for it, and close the HTTP client.

        Args:
            timeout: Seconds to wait for the thread to exit.
        """
        self._stop_event.set()
        atexit.unregister(self._flush_at_exit)
        if self.is_alive():
            self.join(timeout)
        self._client.close()

    def _flush_at_exit(self) -> None:
        try:
            self.flush(timeout=2.0)
        except Exception:  # noqa: S110 - interpreter shutdown must never fail
            pass
