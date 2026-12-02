import asyncio
import contextvars
import threading
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID

import pytest
from blackbox.context import get_trace_id, next_sequence, reset_trace, set_trace

TRACE_A = UUID("00000000-0000-0000-0000-00000000000a")
TRACE_B = UUID("00000000-0000-0000-0000-00000000000b")


def test_sequence_starts_at_one_and_reset_clears_trace() -> None:
    token = set_trace(TRACE_A)
    assert get_trace_id() == TRACE_A
    assert [next_sequence() for _ in range(3)] == [1, 2, 3]
    reset_trace(token)
    assert get_trace_id() is None
    with pytest.raises(LookupError):
        next_sequence()


def test_concurrent_asyncio_tasks_are_independent() -> None:
    async def request(trace_id: UUID) -> tuple[UUID | None, list[int]]:
        token = set_trace(trace_id)
        seqs = []
        for _ in range(5):
            seqs.append(next_sequence())
            await asyncio.sleep(0)  # force interleaving with the other task
        seen = get_trace_id()
        reset_trace(token)
        return seen, seqs

    async def main() -> list[tuple[UUID | None, list[int]]]:
        return list(await asyncio.gather(request(TRACE_A), request(TRACE_B)))

    assert asyncio.run(main()) == [
        (TRACE_A, [1, 2, 3, 4, 5]),
        (TRACE_B, [1, 2, 3, 4, 5]),
    ]
    assert get_trace_id() is None


def test_two_threads_are_independent() -> None:
    barrier = threading.Barrier(2)
    results: dict[UUID, tuple[UUID | None, list[int]]] = {}

    def request(trace_id: UUID) -> None:
        token = set_trace(trace_id)
        seqs = []
        for _ in range(5):
            barrier.wait()  # step both threads in lockstep
            seqs.append(next_sequence())
        results[trace_id] = (get_trace_id(), seqs)
        reset_trace(token)

    threads = [threading.Thread(target=request, args=(t,)) for t in (TRACE_A, TRACE_B)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert results == {
        TRACE_A: (TRACE_A, [1, 2, 3, 4, 5]),
        TRACE_B: (TRACE_B, [1, 2, 3, 4, 5]),
    }


def test_threadpool_sharing_one_trace_never_duplicates() -> None:
    # FastAPI sync endpoints run in threads with a copied context: same state object.
    token = set_trace(TRACE_A)
    try:
        ctx = contextvars.copy_context()
        with ThreadPoolExecutor(max_workers=8) as pool:
            seqs = list(pool.map(lambda _: ctx.copy().run(next_sequence), range(2000)))
    finally:
        reset_trace(token)
    assert sorted(seqs) == list(range(1, 2001))
