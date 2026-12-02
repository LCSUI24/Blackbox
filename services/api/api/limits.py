"""Collector limits: body size guard (R11.4) and per-project rate limit (R11.5).

Intended wiring in the batch endpoint (task 8.5), in this order:
    body = await read_limited_body(request)          # 413 before auth/parsing
    project_id = await require_project(request)      # 401
    request.app.state.rate_limiter.check(project_id) # 429
    batch = EventBatch.model_validate_json(body)     # 422 via reduce_validation_errors
with `app.state.rate_limiter = RateLimiter(clock=app.state.clock)` set at startup.
"""

import math
from collections import deque
from datetime import datetime, timedelta
from uuid import UUID

from fastapi import Request

from api.clock import Clock, SystemClock
from api.errors import ApiError

MAX_BODY_BYTES = 1024 * 1024


def _too_large() -> ApiError:
    return ApiError(413, "payload_too_large", "Request body exceeds 1 MiB")


async def read_limited_body(request: Request, limit: int = MAX_BODY_BYTES) -> bytes:
    """Return the raw body, or raise 413 once it exceeds `limit` bytes.

    Checks `Content-Length` first, then counts streamed bytes, since chunked
    bodies and lying headers are not covered by the header alone.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > limit:
        raise _too_large()
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _too_large()
        chunks.append(chunk)
    return b"".join(chunks)


class RateLimiter:
    """Sliding window: at most `limit` accepted batches per project per window.

    shortcut: per-replica in-process limiter, move to PostgreSQL if the API scales out.
    No lock: `check` never awaits, so it is atomic on the single asyncio event loop.
    """

    def __init__(
        self, limit: int = 60, window_s: int = 60, clock: Clock | None = None
    ) -> None:
        self.limit = limit
        self.window = timedelta(seconds=window_s)
        self.clock: Clock = clock or SystemClock()
        self._hits: dict[UUID, deque[datetime]] = {}

    def check(self, project_id: UUID) -> None:
        """Record one batch for `project_id`, or raise 429 with `Retry-After`."""
        now = self.clock.now()
        hits = self._hits.setdefault(project_id, deque())
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if len(hits) >= self.limit:
            wait = (hits[0] + self.window - now).total_seconds()
            raise ApiError(
                429,
                "rate_limited",
                "Too many batches",
                headers={"Retry-After": str(max(1, math.ceil(wait)))},
            )
        hits.append(now)
