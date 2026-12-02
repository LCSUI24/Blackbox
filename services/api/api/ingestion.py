"""Batch ingestion writer and ``POST /api/v1/events/batch`` (R11.9, R12, R13.8, R16).

Pipeline: size (413) -> auth (401) -> rate limit (429) -> validate (422)
-> redact -> ownership (409) -> one transaction -> commit -> 202.
"""

from datetime import datetime
from typing import Any
from uuid import UUID

from blackbox.redaction import redact
from fastapi import APIRouter, Request
from pydantic import ValidationError
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth import require_project
from api.errors import ApiError, reduce_validation_errors
from api.incidents import upsert_incidents
from api.integrity import StoredEvent, recompute
from api.limits import read_limited_body
from api.schemas.events import EventBatch, EventType, InboundEvent
from api.tables import events, traces

router = APIRouter()


def _trace_conflict() -> ApiError:
    # No trace IDs or other project data in the body (R16.2).
    return ApiError(409, "trace_conflict", "Trace belongs to another project")


def _status_code(payload: Any) -> int | None:
    # safe_payload is client data: only a plausible HTTP status reaches the column
    s = payload.get("status_code") if isinstance(payload, dict) else None
    return s if type(s) is int and 100 <= s <= 599 else None


async def update_traces(
    session: AsyncSession,
    project_id: UUID,
    trace_ids: list[UUID],
    new_events: list[InboundEvent],
) -> None:
    """Recompute integrity and derived columns of every touched trace (R15.4-R15.6).

    ``new_events`` are the newly inserted events in batch array order. An event is
    out of order if its sequence is below the highest sequence seen so far for its
    trace: the stored ``max_sequence_seen`` before this batch, then a running max
    over earlier new events of the same batch. Duplicates never count. Only
    ``out_of_order_count`` depends on arrival order; every other column is derived
    from the full stored event set (CP-5).
    """
    # Lock in sorted id order; the upsert already took these locks in the same order.
    locked = await session.execute(
        select(traces.c.id, traces.c.max_sequence_seen)
        .where(traces.c.project_id == project_id, traces.c.id.in_(trace_ids))
        .order_by(traces.c.id)
        .with_for_update()
    )
    max_seen: dict[UUID, int] = {r.id: r.max_sequence_seen for r in locked}
    out_of_order = dict.fromkeys(trace_ids, 0)
    for ev in new_events:
        if ev.sequence < max_seen[ev.trace_id]:
            out_of_order[ev.trace_id] += 1
        max_seen[ev.trace_id] = max(max_seen[ev.trace_id], ev.sequence)

    # project_id + trace_id filter scopes parent resolution to one project (R16.3).
    stored = await session.execute(
        select(
            events.c.trace_id,
            events.c.event_id,
            events.c.sequence,
            events.c.type,
            events.c.parent_event_id,
            events.c.recorded_at,
            events.c.safe_payload,
        ).where(events.c.project_id == project_id, events.c.trace_id.in_(trace_ids))
    )
    by_trace: dict[UUID, list[Any]] = {tid: [] for tid in trace_ids}
    for row in stored:
        by_trace[row.trace_id].append(row)

    for tid in trace_ids:
        rows = by_trace[tid]
        completeness, anomalies = recompute(
            StoredEvent(r.event_id, r.sequence, r.type, r.parent_event_id) for r in rows
        )
        starts = [
            r.recorded_at
            for r in rows
            if r.type == EventType.request_start.value and r.sequence == 1
        ]
        ends = [r for r in rows if r.type == EventType.request_end.value]
        # highest-sequence request_end; event_id breaks ties independent of arrival
        end = max(ends, key=lambda r: (r.sequence, r.event_id), default=None)
        await session.execute(
            update(traces)
            .where(traces.c.project_id == project_id, traces.c.id == tid)
            .values(
                completeness=completeness,
                anomalies=anomalies,
                started_at=min(starts, default=None),
                ended_at=end.recorded_at if end else None,
                status=_status_code(end.safe_payload) if end else None,
                max_sequence_seen=max_seen[tid],
                out_of_order_count=traces.c.out_of_order_count + out_of_order[tid],
            )
        )


async def after_insert(
    session: AsyncSession,
    project_id: UUID,
    trace_ids: list[UUID],
    new_events: list[InboundEvent],
    now: datetime,
) -> None:
    """Per-trace work inside the ingestion transaction, after events are inserted."""
    await update_traces(session, project_id, trace_ids, new_events)
    await upsert_incidents(session, project_id, new_events, now)


async def ingest(
    session: AsyncSession,
    project_id: UUID,
    batch: list[InboundEvent],
    now: datetime,
) -> tuple[int, int]:
    """Persist one validated batch inside the caller's transaction.

    Returns ``(accepted, duplicates)``. Raises ``ApiError(409)`` if any trace is
    owned by another project; the caller's rollback then leaves nothing written.
    """
    unique: dict[UUID, InboundEvent] = {}
    for ev in batch:
        unique.setdefault(ev.event_id, ev)  # first copy wins (R12.4)
    rows: list[dict[str, Any]] = [
        {
            "project_id": project_id,
            "event_id": ev.event_id,
            "trace_id": ev.trace_id,
            "sequence": ev.sequence,
            "type": ev.type.value,
            "operation": ev.operation,
            "safe_payload": redact(ev.safe_payload),  # only the redacted copy (R10.3)
            "missing_fields": ev.missing_fields or [],
            "recorded_at": ev.recorded_at,
            "received_at": now,
            "parent_event_id": ev.parent_event_id,
        }
        for ev in unique.values()
    ]

    # Sorted so concurrent batches lock shared trace rows in one order (no deadlock).
    trace_ids = sorted({ev.trace_id for ev in batch})

    foreign = await session.execute(
        select(traces.c.id)
        .where(traces.c.id.in_(trace_ids), traces.c.project_id != project_id)
        .limit(1)
    )
    if foreign.first() is not None:
        raise _trace_conflict()

    # Arbiter is uq_traces_id; the WHERE skips rows of other projects, so a trace
    # another project inserted concurrently comes back missing -> 409, not 500.
    stmt = insert(traces).values(
        [
            {"project_id": project_id, "id": tid, "last_received_at": now}
            for tid in trace_ids
        ]
    )
    # Row lock held until commit serializes concurrent batches on one trace.
    upserted = await session.execute(
        stmt.on_conflict_do_update(
            index_elements=[traces.c.id],
            set_={"last_received_at": stmt.excluded.last_received_at},
            where=traces.c.project_id == stmt.excluded.project_id,
        ).returning(traces.c.id)
    )
    if len(upserted.all()) != len(trace_ids):
        raise _trace_conflict()

    inserted = await session.execute(
        insert(events)
        .values(rows)
        .on_conflict_do_nothing(index_elements=[events.c.project_id, events.c.event_id])
        .returning(events.c.event_id)
    )
    new_ids = set(inserted.scalars())
    new_events = [ev for ev in unique.values() if ev.event_id in new_ids]

    await after_insert(session, project_id, trace_ids, new_events, now)
    return len(new_events), len(batch) - len(new_events)


@router.post("/events/batch", status_code=202)
async def post_batch(request: Request) -> dict[str, int]:
    body = await read_limited_body(request)
    project_id = await require_project(request)
    request.app.state.rate_limiter.check(project_id)
    try:
        batch = EventBatch.model_validate_json(body)  # also covers invalid JSON
    except ValidationError as exc:
        raise ApiError(
            422,
            "validation_error",
            "Request validation failed",
            reduce_validation_errors(exc.errors()),
        ) from None
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session, session.begin():
        accepted, duplicates = await ingest(
            session, project_id, batch.events, request.app.state.clock.now()
        )
    return {"accepted": accepted, "duplicates": duplicates}
