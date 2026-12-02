"""Trace completeness and anomalies (R15.1-R15.3, R16.3)."""

from uuid import UUID

from api.integrity import StoredEvent, recompute


def _id(n: int) -> UUID:
    return UUID(int=n)


def _ev(n: int, seq: int, type_: str, parent: int | None = None) -> StoredEvent:
    return StoredEvent(_id(n), seq, type_, _id(parent) if parent else None)


START = _ev(1, 1, "request_start")
SNAP = _ev(2, 2, "state_snapshot", parent=1)
END = _ev(3, 3, "request_end")


def test_complete() -> None:
    assert recompute([END, START, SNAP]) == ("complete", [])


def test_missing_start() -> None:
    first = _ev(1, 1, "domain_event")
    assert recompute([first, SNAP, END]) == ("incomplete", ["missing_start"])


def test_missing_end() -> None:
    assert recompute([START, SNAP]) == ("incomplete", ["missing_end"])


def test_sequence_gap() -> None:
    assert recompute([START, _ev(3, 3, "request_end")]) == (
        "incomplete",
        ["sequence_gap"],
    )


def test_duplicate_sequence() -> None:
    dup = _ev(4, 2, "domain_event")
    assert recompute([START, SNAP, dup, END]) == ("incomplete", ["duplicate_sequence"])


def test_missing_parent_and_sorted() -> None:
    # parent 99 is absent from this trace's set (e.g. it belongs to another project)
    orphan = _ev(2, 2, "domain_event", parent=99)
    assert recompute([orphan, END]) == (
        "incomplete",
        ["missing_parent", "missing_start", "sequence_gap"],
    )


def test_empty_trace() -> None:
    assert recompute([]) == ("incomplete", ["missing_end", "missing_start"])
