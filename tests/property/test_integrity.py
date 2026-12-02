"""Trace completeness property test (pure, no DB)."""

from collections import Counter
from uuid import UUID

from api.integrity import StoredEvent, recompute
from hypothesis import event, given
from hypothesis import strategies as st

MIDDLE_TYPES = ["domain_event", "state_snapshot", "exception"]
ALL_TYPES = ["request_start", *MIDDLE_TYPES, "request_end"]
MUTATIONS = [
    "drop_seq",  # gap, or missing_start when sequence 1 is dropped
    "duplicate_seq",
    "drop_end",
    "dangling_parent",
    "valid_parent",  # resolved parent must not flag anything
    "second_end",  # earlier or later extra request_end
    "trailing_event",  # sequence after the end
    "start_not_at_1",
]


def _ref(events: list[StoredEvent]) -> tuple[str, list[str]]:
    """Reference model written from Requirement 15.1/15.2, not from integrity.py.

    Several request_end events: the range is 1..highest end sequence, since a
    rule like "first received end" would depend on arrival order (R15.5, CP-5).
    Sequences above the end fall outside 1..end and count as a gap.
    """
    counts = Counter(e.sequence for e in events)
    ids = {e.event_id for e in events}
    end_seqs = sorted(e.sequence for e in events if e.type == "request_end")
    anomalies = []
    if not [e for e in events if e.type == "request_start" and e.sequence == 1]:
        anomalies.append("missing_start")
    if not end_seqs:
        anomalies.append("missing_end")
    if any(n > 1 for n in counts.values()):
        anomalies.append("duplicate_sequence")
    if end_seqs:
        last = end_seqs[-1]
        missing = [s for s in range(1, last + 1) if counts[s] == 0]
        outside = [s for s in counts if not 1 <= s <= last]
        if missing or outside:
            anomalies.append("sequence_gap")
    for e in events:
        if e.parent_event_id is not None and e.parent_event_id not in ids:
            anomalies.append("missing_parent")
            break
    return ("complete" if not anomalies else "incomplete"), sorted(anomalies)


@st.composite
def _traces(draw: st.DrawFn) -> list[StoredEvent]:
    """A complete trace 1..n with a random subset of targeted mutations."""
    n = draw(st.integers(2, 8))
    types = ["request_start"]
    types += [draw(st.sampled_from(MIDDLE_TYPES)) for _ in range(n - 2)]
    types += ["request_end"]
    events = [StoredEvent(UUID(int=s), s, t, None) for s, t in enumerate(types, 1)]
    next_id = 1000  # fresh ids never collide with UUID(int=1..n)

    def fresh() -> UUID:
        nonlocal next_id
        next_id += 1
        return UUID(int=next_id)

    # st.just([]) keeps unmutated (complete) traces frequent.
    mutations = draw(
        st.just([])
        | st.lists(st.sampled_from(MUTATIONS), min_size=1, max_size=3, unique=True)
    )
    for m in mutations:
        if not events:
            break
        if m == "drop_seq":
            events.pop(draw(st.integers(0, len(events) - 1)))
        elif m == "duplicate_seq":
            seq = draw(st.sampled_from([e.sequence for e in events]))
            t = draw(st.sampled_from(ALL_TYPES))
            events.append(StoredEvent(fresh(), seq, t, None))
        elif m == "drop_end":
            events = [e for e in events if e.type != "request_end"]
        elif m in ("dangling_parent", "valid_parent"):
            i = draw(st.integers(0, len(events) - 1))
            parent = fresh() if m == "dangling_parent" else events[0].event_id
            events[i] = events[i]._replace(parent_event_id=parent)
        elif m == "second_end":
            seq = draw(st.integers(1, n + 2))
            events.append(StoredEvent(fresh(), seq, "request_end", None))
        elif m == "trailing_event":
            t = draw(st.sampled_from(MIDDLE_TYPES))
            events.append(StoredEvent(fresh(), n + draw(st.integers(1, 3)), t, None))
        elif m == "start_not_at_1":
            events = [
                e._replace(type="domain_event") if e.type == "request_start" else e
                for e in events
            ]
            events.append(StoredEvent(fresh(), n + 1, "request_start", None))
    return events


# Property 6: CP-6 Completeness Exactness (prop_completeness_exact)
# **Validates: Requirements 15.1, 15.2, 15.3**
@given(data=st.data(), events=_traces())
def test_prop_completeness_exact(
    data: st.DataObject, events: list[StoredEvent]
) -> None:
    expected = _ref(events)
    event(f"completeness={expected[0]}")
    for a in expected[1]:
        event(f"anomaly={a}")
    assert recompute(events) == expected
    shuffled = data.draw(st.permutations(events), label="shuffled")
    assert recompute(shuffled) == expected
