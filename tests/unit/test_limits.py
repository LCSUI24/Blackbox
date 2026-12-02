"""Body size guard (R11.4) and per-project rate limiter (R11.5)."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from api.errors import ApiError, install_error_handlers
from api.limits import MAX_BODY_BYTES, RateLimiter, read_limited_body
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

P1 = UUID("00000000-0000-0000-0000-0000000000a1")
P2 = UUID("00000000-0000-0000-0000-0000000000a2")


class FixedClock:
    def __init__(self) -> None:
        self.t = datetime(2026, 12, 1, tzinfo=UTC)

    def now(self) -> datetime:
        return self.t


def test_rate_limit_60_pass_61st_429_then_reopens() -> None:
    clock = FixedClock()
    rl = RateLimiter(clock=clock)
    for i in range(60):
        clock.t += timedelta(milliseconds=100 if i else 0)
        rl.check(P1)
    # Oldest hit at t0, now t0+5.9s: it leaves the window at t0+60s -> 55 s (ceil).
    with pytest.raises(ApiError) as e:
        rl.check(P1)
    assert e.value.status == 429 and e.value.code == "rate_limited"
    assert e.value.headers["Retry-After"] == "55"
    rl.check(P2)  # other project unaffected
    clock.t += timedelta(seconds=54, milliseconds=100)  # oldest is exactly 60 s old
    rl.check(P1)
    with pytest.raises(ApiError):
        rl.check(P1)  # only one slot freed


def test_retry_after_is_at_least_one() -> None:
    clock = FixedClock()
    rl = RateLimiter(limit=1, window_s=60, clock=clock)
    rl.check(P1)
    clock.t += timedelta(seconds=59, milliseconds=999)
    with pytest.raises(ApiError) as e:
        rl.check(P1)
    assert e.value.headers["Retry-After"] == "1"


def _client() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.post("/b")
    async def b(request: Request) -> dict[str, int]:
        return {"n": len(await read_limited_body(request))}

    return TestClient(app)


def test_body_at_limit_ok() -> None:
    r = _client().post("/b", content=b"x" * MAX_BODY_BYTES)
    assert r.status_code == 200 and r.json() == {"n": MAX_BODY_BYTES}


def test_content_length_over_limit_413() -> None:
    r = _client().post("/b", content=b"x" * (MAX_BODY_BYTES + 1))
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"


def test_chunked_body_over_limit_413() -> None:
    def gen() -> Iterator[bytes]:
        for _ in range(17):
            yield b"x" * 65536  # 17 * 64 KiB > 1 MiB, no Content-Length

    r = _client().post("/b", content=gen())
    assert r.status_code == 413
    assert r.json()["error"]["code"] == "payload_too_large"
