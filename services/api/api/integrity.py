"""Trace completeness and anomalies from the stored event set (R15, R16.3).

Pure: no DB. The caller passes every stored event of ONE trace of ONE project,
already filtered by `project_id` and `trace_id`. That filter is what scopes
parent resolution to the same project and trace (R16.3).
"""

from collections.abc import Iterable
from typing import NamedTuple
from uuid import UUID


class StoredEvent(NamedTuple):
    event_id: UUID
    sequence: int
    type: str
    parent_event_id: UUID | None


def recompute(events: Iterable[StoredEvent]) -> tuple[str, list[str]]:
    """Return (completeness, sorted anomalies); completeness matches the DB CHECK."""
    events = list(events)
    seqs = [e.sequence for e in events]
    ids = {e.event_id for e in events}
    ends = [e.sequence for e in events if e.type == "request_end"]
    anomalies: set[str] = set()
    if not any(e.type == "request_start" and e.sequence == 1 for e in events):
        anomalies.add("missing_start")
    if not ends:
        anomalies.add("missing_end")
    if len(seqs) != len(set(seqs)):
        anomalies.add("duplicate_sequence")
    # max end keeps the result independent of arrival order (CP-5)
    if ends and set(seqs) != set(range(1, max(ends) + 1)):
        anomalies.add("sequence_gap")
    if any(
        e.parent_event_id is not None and e.parent_event_id not in ids for e in events
    ):
        anomalies.add("missing_parent")
    return ("incomplete" if anomalies else "complete"), sorted(anomalies)
