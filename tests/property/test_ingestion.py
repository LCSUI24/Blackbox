"""Ingestion property tests against real PostgreSQL."""

import asyncio
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from api.ingestion import ingest
from api.schemas.events import EventBatch, _has_nul
from blackbox.redaction import redact
from hypothesis import given, settings
from hypothesis import strategies as st
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests._db import truncate_all

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PROJECT = UUID("00000000-0000-0000-0000-0000000000a1")
TRACES = [UUID(int=0xAA), UUID(int=0xBB)]

# Includes a forbidden key so "first copy" is compared after redaction.
_payloads = st.dictionaries(
    st.sampled_from(["amount", "note", "balance", "api_key"]),
    st.integers(0, 10**6) | st.text(max_size=8),
    max_size=3,
)


@st.composite
def _scenario(
    draw: st.DrawFn,
) -> tuple[list[list[dict[str, Any]]], list[list[tuple[int, int]]]]:
    """Distinct events (each with 1-3 payload versions) and batches of
    ``(event, version)`` submissions; every event is submitted at least once."""
    n = draw(st.integers(1, 8))
    versions = [draw(st.lists(_payloads, min_size=1, max_size=3)) for _ in range(n)]
    events = [
        [
            {
                "event_id": str(UUID(int=i + 1)),
                "trace_id": str(draw(st.sampled_from(TRACES))),
                "sequence": i + 1,
                "recorded_at": "2026-01-01T11:59:59+00:00",
                "type": "domain_event",
                "operation": "checkout",
                "safe_payload": p,
            }
            for p in versions[i]
        ]
        for i in range(n)
    ]
    extra = draw(st.lists(st.integers(0, n - 1), max_size=16))
    picks = draw(st.permutations(list(range(n)) + extra))
    subs = [(i, draw(st.integers(0, len(events[i]) - 1))) for i in picks]
    cuts = sorted(draw(st.sets(st.integers(1, len(subs) - 1))) if len(subs) > 1 else [])
    bounds = [0, *cuts, len(subs)]
    return events, [subs[a:b] for a, b in zip(bounds, bounds[1:], strict=False)]


async def _run(
    engine: AsyncEngine,
    events: list[list[dict[str, Any]]],
    batches: list[list[tuple[int, int]]],
) -> tuple[int, int, list[Any], list[list[tuple[int, int]]]]:
    await truncate_all(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO projects (id, name, key_hash) VALUES (:id, 'p', 'h')"),
            {"id": PROJECT},
        )
    sm = async_sessionmaker(engine)
    accepted = duplicates = 0
    kept: list[list[tuple[int, int]]] = []
    for batch in batches:
        # Validate like the endpoint: a NUL anywhere rejects the whole batch (422).
        body = {"events": [events[i][v] for i, v in batch]}
        try:
            models = EventBatch.model_validate(body).events
        except ValidationError as exc:
            assert {e["type"] for e in exc.errors()} == {"contains_nul"}
            assert any(_has_nul(events[i][v]["safe_payload"]) for i, v in batch)
            continue
        assert not any(_has_nul(events[i][v]["safe_payload"]) for i, v in batch)
        kept.append(batch)
        session: AsyncSession
        async with sm() as session, session.begin():
            a, d = await ingest(session, PROJECT, models, NOW)
        accepted += a
        duplicates += d
    async with engine.begin() as conn:
        rows = (
            await conn.execute(
                text(
                    "SELECT project_id, event_id, count(*) OVER "
                    "(PARTITION BY project_id, event_id), safe_payload FROM events"
                )
            )
        ).all()
    return accepted, duplicates, list(rows), kept


# Property 4: CP-4 Deduplication Idempotence (prop_no_duplicate_storage)
# **Validates: Requirements 12.1, 12.2, 12.3, 12.4**
@settings(deadline=None)
@given(scenario=_scenario())
def test_prop_no_duplicate_storage(
    pg_engine: AsyncEngine,
    scenario: tuple[list[list[dict[str, Any]]], list[list[tuple[int, int]]]],
) -> None:
    events, batches = scenario
    accepted, duplicates, rows, kept = asyncio.run(_run(pg_engine, events, batches))

    submissions = [s for b in kept for s in b]
    first: dict[int, int] = {}
    for i, v in submissions:
        first.setdefault(i, v)

    assert all(count == 1 for _, _, count, _ in rows)
    assert len(rows) == len(first)
    assert accepted == len(first)
    assert accepted + duplicates == len(submissions)
    stored = {event_id: payload for _, event_id, _, payload in rows}
    for i, version in first.items():
        expected = redact(events[i][version]["safe_payload"])
        assert stored[UUID(events[i][version]["event_id"])] == expected
