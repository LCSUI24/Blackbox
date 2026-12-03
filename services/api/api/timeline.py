"""Timeline query: one trace's events in display order (R13.7, R16.4)."""

from typing import Any
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.tables import events


async def get_timeline(
    session: AsyncSession, project_id: UUID, trace_id: UUID, limit: int | None = None
) -> list[Row[Any]]:
    """Events of one trace of the given project, ordered by
    ``sequence, received_at, event_id`` (served by ``idx_events_timeline``),
    at most ``limit`` rows when given."""
    stmt = (
        select(events)
        .where(events.c.project_id == project_id, events.c.trace_id == trace_id)
        .order_by(events.c.sequence, events.c.received_at, events.c.event_id)
    )
    if limit is not None:
        stmt = stmt.limit(limit)
    result = await session.execute(stmt)
    return list(result.all())
