import asyncio
from collections import defaultdict
from typing import Any

from blackbox import BlackBoxMiddleware, get_drop_count, init, record_event
from blackbox import config as sdk_config
from hypothesis import given
from hypothesis import strategies as st

KEY = "bbk_test_0000000000000000000000000000000000000000000"
SCHEMA = {"step": {"n": "int"}}


async def _app(scope: Any, receive: Any, send: Any) -> None:
    for n in range(scope["hook_calls"]):
        record_event("step", {"n": n})
        await asyncio.sleep(0)  # yield so concurrent requests interleave
    await send({"type": "http.response.start", "status": 200, "headers": []})
    await send({"type": "http.response.body", "body": b""})


async def _receive() -> dict[str, Any]:
    return {"type": "http.request", "body": b"", "more_body": False}


async def _send(_: Any) -> None:
    return None


async def _run(hook_counts: list[int]) -> None:
    mw = BlackBoxMiddleware(_app)
    await asyncio.gather(
        *(
            mw({"type": "http", "method": "POST", "hook_calls": c}, _receive, _send)
            for c in hook_counts
        )
    )


# Property 7: CP-7 Sequence Monotonicity (prop_sequence_monotonic)
# **Validates: Requirements 4.2, 6.2, 6.5**
@given(hook_counts=st.lists(st.integers(0, 8), min_size=1, max_size=6))
def test_prop_sequence_monotonic(hook_counts: list[int]) -> None:
    previous = sdk_config._sdk
    sdk = init(
        "http://localhost:8000",
        KEY,
        safe_fields=SCHEMA,
        queue_capacity=1000,
        start_sender=False,
    )
    try:
        asyncio.run(_run(hook_counts))
        events = sdk.queue.drain(max_items=1000)
        assert get_drop_count() == 0

        by_trace: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for event in events:
            by_trace[event["trace_id"]].append(event)
        assert len(by_trace) == len(hook_counts)  # one independent trace per request

        expected_sizes = sorted(c + 2 for c in hook_counts)  # + start + end
        assert sorted(len(t) for t in by_trace.values()) == expected_sizes
        for trace_events in by_trace.values():
            n = len(trace_events)
            assert sorted(e["sequence"] for e in trace_events) == list(range(1, n + 1))
            ordered = sorted(trace_events, key=lambda e: e["sequence"])
            assert ordered[0]["type"] == "request_start"
            assert ordered[-1]["type"] == "request_end"
            # per-trace enqueue order already matches sequence order
            assert [e["sequence"] for e in trace_events] == list(range(1, n + 1))
    finally:
        sdk_config._sdk = previous
