"""Events and state endpoints return exactly the timeline order (CP-5).

Data goes in through the real Collector over HTTP; the expected rows come from
``get_timeline`` on the same database.
"""

import asyncio
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import pytest
from api.keys import hash_key
from api.limits import RateLimiter
from api.main import create_app
from api.schemas.reads import EventView
from api.tables import projects
from api.timeline import get_timeline
from fastapi.testclient import TestClient
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import insert
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from tests._db import truncate_all

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
TRACE = UUID(int=0xAA)
TYPES = ["request_start", "domain_event", "state_snapshot", "exception", "request_end"]
SIDES = st.one_of(
    st.dictionaries(st.sampled_from(["balance", "order_count"]), st.integers(0, 9)),
    st.lists(st.integers(0, 9), max_size=2),
    st.text(st.characters(exclude_characters="\x00"), max_size=3),  # NUL is a 422
    st.none(),
)


class Clock:
    def __init__(self) -> None:
        self.current = NOW

    def now(self) -> datetime:
        return self.current


class Env:
    def __init__(self, client: TestClient, engine: AsyncEngine, clock: Clock) -> None:
        self.client, self.engine, self.clock = client, engine, clock

    def reset(self) -> None:
        """Clean DB with one project, clock at NOW and an empty rate window."""

        async def go() -> None:
            await truncate_all(self.engine)
            async with self.engine.begin() as conn:
                await conn.execute(
                    insert(projects).values(
                        name="p",
                        key_hash=hash_key(KEY),
                        read_key_hash=hash_key(READ_KEY),
                    )
                )

        asyncio.run(go())
        self.clock.current = NOW
        app: Any = self.client.app
        app.state.rate_limiter = RateLimiter(clock=self.clock)

    def post(self, batch: list[dict[str, Any]]) -> None:
        self.clock.current += timedelta(seconds=1)  # distinct received_at per batch
        r = self.client.post(
            "/api/v1/events/batch",
            json={"events": batch},
            headers={"Authorization": "Bearer " + KEY},
        )
        assert r.status_code == 202, r.text

    def get(self, path: str) -> Any:
        r = self.client.get(
            f"/api/v1/traces/{TRACE}/{path}",
            headers={"Authorization": "Bearer " + READ_KEY},
        )
        assert r.status_code == 200, r.text
        return r.json()

    def timeline(self) -> list[Any]:
        async def go() -> list[Any]:
            async with async_sessionmaker(self.engine)() as session:
                (project_id,) = (
                    await session.execute(
                        projects.select().with_only_columns(projects.c.id)
                    )
                ).one()
                return await get_timeline(session, project_id, TRACE)

        return asyncio.run(go())


@pytest.fixture(scope="module")
def env(pg_engine: AsyncEngine, pg_url: str) -> Iterator[Env]:
    clock = Clock()
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BLACKBOX_DATABASE_URL", pg_url)
        mp.setenv("BLACKBOX_RETENTION_ENABLED", "false")
        mp.delenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", raising=False)
        mp.delenv("BLACKBOX_BOOTSTRAP_READ_KEY", raising=False)
        with TestClient(create_app(clock=clock)) as client:
            yield Env(client, pg_engine, clock)


def _event(i: int, seq: int, kind: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=i + 1)),
        "trace_id": str(TRACE),
        "sequence": seq,
        "recorded_at": (NOW - timedelta(seconds=60)).isoformat(),
        "type": kind,
        "operation": "checkout",
        "safe_payload": payload,
    }


@st.composite
def _batches(draw: st.DrawFn) -> list[list[dict[str, Any]]]:
    """Events with duplicate sequences and malformed snapshot sides, shuffled
    into batches, some batches re-posted."""
    n = draw(st.integers(1, 12))
    events = []
    for i in range(n):
        kind = draw(st.sampled_from(TYPES))
        payload: dict[str, Any] = {}
        if kind == "state_snapshot":
            for side in ("pre", "post"):
                value = draw(SIDES)
                if value is not None:
                    payload[side] = value
        events.append(_event(i, draw(st.integers(1, max(1, n // 2))), kind, payload))
    order = draw(st.permutations(events))
    cuts = sorted(draw(st.sets(st.integers(1, n - 1)))) if n > 1 else []
    bounds = [0, *cuts, n]
    batches = [order[a:b] for a, b in zip(bounds, bounds[1:], strict=False)]
    reposts = draw(st.lists(st.sampled_from(batches), max_size=2))
    return batches + reposts


def _side(payload: dict[str, Any], key: str) -> dict[str, Any]:
    v = payload.get(key)
    return v if isinstance(v, dict) else {}


def _expected(rows: list[Any]) -> tuple[list[Any], list[Any]]:
    evs = [EventView.model_validate(r, from_attributes=True) for r in rows]
    events = [e.model_dump(mode="json") for e in evs]
    state = [
        {
            "event_id": str(r.event_id),
            "sequence": r.sequence,
            "operation": r.operation,
            "pre": _side(r.safe_payload, "pre"),
            "post": _side(r.safe_payload, "post"),
            "missing_fields": r.missing_fields,
        }
        for r in rows
        if r.type == "state_snapshot"
    ]
    return events, state


# Property 5: CP-5 Events Order Equals Timeline (prop_events_match_timeline)
# **Validates: Requirements 7.3, 7.4, 8.1, 8.2**
@settings(deadline=None)
@given(batches=_batches())
def test_prop_events_match_timeline(
    env: Env, batches: list[list[dict[str, Any]]]
) -> None:
    env.reset()
    for batch in batches:
        env.post(batch)
    rows = env.timeline()
    want_events, want_state = _expected(rows)
    assert len(rows) == len({e["event_id"] for b in batches for e in b})  # deduped

    events, state = env.get("events"), env.get("state")
    assert events == {"items": want_events, "truncated": False}
    assert state == {"items": want_state, "truncated": False}


def test_events_truncated_at_1000(env: Env) -> None:
    env.reset()
    snapshot = {"pre": {"balance": 1}, "post": {"balance": 0}}
    all_events = [_event(i, i + 1, "state_snapshot", snapshot) for i in range(1001)]
    for k in range(0, 1001, 100):
        env.post(all_events[k : k + 100])
    want_events, want_state = _expected(env.timeline()[:1000])

    events, state = env.get("events"), env.get("state")
    assert len(events["items"]) == 1000 and events["truncated"] is True
    assert events["items"] == want_events
    assert len(state["items"]) == 1000 and state["truncated"] is True
    assert state["items"] == want_state
