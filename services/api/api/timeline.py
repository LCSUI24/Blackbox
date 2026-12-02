"""Timeline query: one trace's events in display order (R13.7, R16.4)."""

from typing import Any
from uuid import UUID

from sqlalchemy import Row, select
from sqlalchemy.ext.asyncio import AsyncSession

from api.tables import events


async def get_timeline(
    session: AsyncSession, project_id: UUID, trace_id: UUID
) -> list[Row[Any]]:
    """Events of one trace of the given project, ordered by
    ``sequence, received_at, event_id`` (served by ``idx_events_timeline``)."""
    result = await session.execute(
        select(events)
        .where(events.c.project_id == project_id, events.c.trace_id == trace_id)
        .order_by(events.c.sequence, events.c.received_at, events.c.event_id)
    )
    return list(result.all())
