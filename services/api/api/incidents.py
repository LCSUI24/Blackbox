"""Incident detection inside the ingestion transaction (R14).

Per Requirement 14.2/14.4 the opening trigger is the earliest-*ingested* one:
the lowest-sequence trigger of the batch that first carries a trigger. A later
batch with a lower-sequence trigger only bumps ``last_seen_at`` (trigger kept).
"""

from collections.abc import Iterable
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from api.schemas.events import EventType, InboundEvent
from api.tables import incidents

_MAX_INVARIANT_ID = 128  # same bound as `operation`; the column is TEXT


def trigger_of(ev: InboundEvent) -> str | None:
    """Return the incident trigger an event represents, or ``None``."""
    if ev.type is EventType.exception:
        return "exception"
    if ev.type is EventType.request_end:
        s = ev.safe_payload.get("status_code")
        # client JSON: bool is an int subclass, so check the exact type
        return "http_5xx" if type(s) is int and 500 <= s <= 599 else None
    if ev.type is EventType.domain_event and ev.operation == "invariant_violation":
        return "invariant_violation"
    return None


def _invariant_id(payload: dict[str, Any]) -> str | None:
    v = payload.get("invariant_id")
    return v if isinstance(v, str) and 0 < len(v) <= _MAX_INVARIANT_ID else None


async def upsert_incidents(
    session: AsyncSession,
    project_id: UUID,
    new_events: Iterable[InboundEvent],
    now: datetime,
) -> None:
    """Open or touch one incident per trace that got a new trigger event.

    ``new_events`` are only the rows this batch actually inserted, so duplicates
    and late non-trigger events never touch an incident (R14.4, R14.5).
    """
    opening: dict[UUID, tuple[int, UUID, str, InboundEvent]] = {}
    for ev in new_events:
        trig = trigger_of(ev)
        if trig is None:
            continue
        cand = (ev.sequence, ev.event_id, trig, ev)  # event_id breaks sequence ties
        cur = opening.get(ev.trace_id)
        if cur is None or cand[:2] < cur[:2]:
            opening[ev.trace_id] = cand
    if not opening:
        return

    rows = [
        {
            "project_id": project_id,
            "trace_id": tid,
            "status": "OPEN",
            "trigger": trig,
            "invariant_id": (
                _invariant_id(ev.safe_payload)
                if trig == "invariant_violation"
                else None
            ),
            "opened_at": now,
            "last_seen_at": now,
        }
        for tid, (_, _, trig, ev) in sorted(opening.items())  # stable lock order
    ]
    stmt = insert(incidents).values(rows)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[incidents.c.project_id, incidents.c.trace_id],
            set_={"last_seen_at": stmt.excluded.last_seen_at},
        )
    )
