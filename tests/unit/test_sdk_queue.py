import time

from blackbox.queue import DEFAULT_CAPACITY, EventQueue


def test_default_capacity_is_1000() -> None:
    q = EventQueue()
    assert all(q.enqueue({"i": i}) for i in range(DEFAULT_CAPACITY))
    assert DEFAULT_CAPACITY == 1000
    assert q.enqueue({"i": "overflow"}) is False
    assert q.get_drop_count() == 1


def test_overflow_drops_and_counts_without_blocking() -> None:
    q = EventQueue(capacity=2)
    assert q.enqueue({"i": 0}) and q.enqueue({"i": 1})
    start = time.monotonic()
    results = [q.enqueue({"i": n}) for n in range(50)]
    assert time.monotonic() - start < 1.0
    assert results == [False] * 50
    assert q.get_drop_count() == 50
    assert q.drain() == [{"i": 0}, {"i": 1}]  # overflow never displaced queued events


def test_drain_caps_at_100_fifo() -> None:
    q = EventQueue()
    for i in range(250):
        q.enqueue({"i": i})
    first = q.drain()
    assert [e["i"] for e in first] == list(range(100))
    assert len(q.drain()) == 100
    assert len(q.drain()) == 50
    assert q.drain() == []
    assert q.get_drop_count() == 0


def test_count_drop_adds_n() -> None:
    q = EventQueue()
    q.count_drop()
    q.count_drop(7)
    assert q.get_drop_count() == 8
