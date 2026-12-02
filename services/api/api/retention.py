"""Telemetry retention: hard-delete traces idle for more than 7 days (R13.9)."""

import asyncio
import logging
from datetime import datetime, timedelta

from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.clock import Clock
from api.tables import traces

RETENTION = timedelta(days=7)
log = logging.getLogger(__name__)


async def purge_expired(session: AsyncSession, now: datetime) -> int:
    """Delete traces with `last_received_at < now - 7 days`; return how many.

    Events and incidents go with them through `ON DELETE CASCADE`.
    """
    result = await session.execute(
        delete(traces).where(traces.c.last_received_at < now - RETENTION)
    )
    await session.commit()
    deleted: int = result.rowcount  # type: ignore[attr-defined]
    log.info("retention purged %d traces", deleted)
    return deleted


async def run_hourly(
    sessionmaker: async_sessionmaker[AsyncSession], clock: Clock, interval_s: float
) -> None:
    """Purge once now, then every `interval_s`; a failed run never stops the loop."""
    while True:
        try:
            async with sessionmaker() as session:
                await purge_expired(session, clock.now())
        except Exception as exc:  # keep the API alive; log the class, never values
            log.error("retention purge failed: %s", type(exc).__name__)
        await asyncio.sleep(interval_s)
