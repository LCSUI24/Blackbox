"""Incident trigger correctness against PostgreSQL (CP-10)."""

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from api.ingestion import ingest
from api.schemas.events import EventBatch
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from tests._db import truncate_all

NOW = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
PROJECT = UUID("00000000-0000-0000-0000-0000000000c1")
TYPES = ["request_start", "domain_event", "state_snapshot", "exception", "request_end"]
OPERATIONS = ["checkout", "invariant_violation", "invariant_violations"]
# Status look-alikes: only ints 500..599 (not bool, not str) are triggers.
STATUSES: list[Any] = [200, 404, 499, 500, 503, 599, 600, True, "500", None]
INVARIANT_IDS: list[Any] = ["balance_preserved", "", 7, "x" * 128, "x" * 129, None]
MISSING = object()

Scenario = tuple[list[dict[str, Any]], list[list[int]]]


@st.composite
def _scenario(draw: st.DrawFn) -> Scenario:
    """Events of 1-3 traces with trigger look-alikes, and a batching of them:
    a shuffled split plus extra batches that re-send already-drawn events."""
    n_traces = draw(st.integers(1, 3))
    sizes = [draw(st.integers(1, 6)) for _ in range(n_traces)]
    total = sum(sizes)
    ids = draw(st.permutations([UUID(int=i + 1) for i in range(total)]))
    events: list[dict[str, Any]] = []
    for t, size in enumerate(sizes):
        for _ in range(size):
            kind = draw(st.sampled_from(TYPES))
            payload: dict[str, Any] = {}
            if kind == "request_end":
                status = draw(st.sampled_from([MISSING, *STATUSES]))
                if status is not MISSING:
                    payload["status_code"] = status
            inv = draw(st.sampled_from([MISSING, *INVARIANT_IDS]))
            if inv is not MISSING:
                payload["invariant_id"] = inv
            events.append(
                {
                    "event_id": str(ids[len(events)]),
                    "trace_id": str(UUID(int=0x100 + t)),
                    "sequence": draw(st.integers(1, 8)),  # gaps and ties allowed
                    "recorded_at": NOW.isoformat(),
                    "type": kind,
                    "operation": draw(st.sampled_from(OPERATIONS)),
                    "safe_payload": payload,
                }
            )
    return events, _batches(draw, total)


def _batches(draw: st.DrawFn, total: int) -> list[list[int]]:
    """A shuffled split of `total` events plus re-sending extra batches."""
    order = draw(st.permutations(range(total)))
    cuts = sorted(draw(st.sets(st.integers(1, total - 1)))) if total > 1 else []
    bounds = [0, *cuts, total]
    batches = [list(order[a:b]) for a, b in zip(bounds, bounds[1:], strict=False)]
    for _ in range(draw(st.integers(0, 2))):  # re-posts and intra-batch repeats
        extra = draw(st.lists(st.integers(0, total - 1), min_size=1, max_size=4))
        batches.insert(draw(st.integers(0, len(batches))), extra)
    return batches


MAX_INT = 2**53 - 1
VIOLATION = {"result": "VIOLATED", "missing": []}
# One-field corruptions of a Confirmed_Violation; each leaves a `result` key.
MALFORMED: list[tuple[str, Any]] = [
    ("result", "PASS"),
    ("result", "INSUFFICIENT_EVIDENCE"),
    ("result", None),
    ("expected", "350000"),
    ("expected", True),
    ("expected", MAX_INT + 1),
    ("actual", -MAX_INT - 1),
    ("actual", None),
    ("missing", ["input.amount"]),
    ("missing", None),
    ("invariant_id", ""),
    ("invariant_id", 7),
    ("invariant_id", MISSING),
]
FILLERS = [
    ("request_start", "POST"),
    ("state_snapshot", "checkout"),
    ("request_end", "POST /checkout"),
]
RESULT_KINDS = ["confirmed", "legacy", "pass", "insufficient", "malformed", "filler"]


@st.composite
def _result_scenario(draw: st.DrawFn) -> Scenario:
    """Traces of Result_Events, Legacy_Violations, malformed structured
    violations and non-trigger fillers (request_end 200), batched as above."""
    n_traces = draw(st.integers(1, 3))
    sizes = [draw(st.integers(1, 5)) for _ in range(n_traces)]
    total = sum(sizes)
    ids = draw(st.permutations([UUID(int=i + 1) for i in range(total)]))
    ints = st.integers(-MAX_INT, MAX_INT)
    inv_ids = st.sampled_from(["checkout_debits_once", "stock_non_negative"])
    events: list[dict[str, Any]] = []
    for t, size in enumerate(sizes):
        for _ in range(size):
            kind = draw(st.sampled_from(RESULT_KINDS))
            type_, op = "domain_event", "invariant_violation"
            payload: dict[str, Any] = {
                **VIOLATION,
                "invariant_id": draw(inv_ids),
                "expected": draw(ints),
                "actual": draw(ints),
            }
            if kind == "legacy":
                payload = {"invariant_id": draw(inv_ids), "expected": draw(ints)}
            elif kind in ("pass", "insufficient"):
                op = "invariant_check"
                payload["result"] = (
                    "PASS" if kind == "pass" else "INSUFFICIENT_EVIDENCE"
                )
            elif kind == "malformed":
                key, value = draw(st.sampled_from(MALFORMED))
                if value is MISSING:
                    del payload[key]
                else:
                    payload[key] = value
            elif kind == "filler":
                type_, op = draw(st.sampled_from(FILLERS))
                payload = {"status_code": 200} if type_ == "request_end" else {}
            events.append(
                {
                    "event_id": str(ids[len(events)]),
                    "trace_id": str(UUID(int=0x100 + t)),
                    "sequence": draw(st.integers(1, 8)),
                    "recorded_at": NOW.isoformat(),
                    "type": type_,
                    "operation": op,
                    "safe_payload": payload,
                }
            )
    return events, _batches(draw, total)


def _model_trigger(ev: dict[str, Any]) -> str | None:
    """Incident_Trigger from the glossary, written independently of the API."""
    status = ev["safe_payload"].get("status_code")
    if ev["type"] == "exception":
        return "exception"
    if ev["type"] == "request_end" and type(status) is int and 500 <= status <= 599:
        return "http_5xx"
    p = ev["safe_payload"]
    if ev["type"] == "domain_event" and ev["operation"] == "invariant_violation":
        if "result" not in p or _model_confirmed(p):  # Legacy or Confirmed
            return "invariant_violation"
    return None


def _model_confirmed(p: dict[str, Any]) -> bool:
    """Confirmed_Violation from the glossary, written independently of the API."""

    def safe(v: Any) -> bool:
        return type(v) is int and -(2**53 - 1) <= v <= 2**53 - 1

    inv = p.get("invariant_id")
    return (
        p.get("result") == "VIOLATED"
        and isinstance(inv, str)
        and 0 < len(inv) <= 128
        and safe(p.get("expected"))
        and safe(p.get("actual"))
        and p.get("missing") == []
    )


def _model(
    events: list[dict[str, Any]], batches: list[list[int]]
) -> dict[UUID, tuple[Any, ...]]:
    """Expected incidents per trace from Requirement 14, batch k at NOW + k s."""
    seen: set[str] = set()
    out: dict[UUID, tuple[Any, ...]] = {}
    for k, batch in enumerate(batches):
        at = NOW + timedelta(seconds=k)
        opening: dict[UUID, tuple[int, UUID, dict[str, Any]]] = {}
        for i in batch:
            ev = events[i]
            if ev["event_id"] in seen:  # duplicate: never touches an incident
                continue
            seen.add(ev["event_id"])
            if _model_trigger(ev) is None:
                continue
            tid, cand = UUID(ev["trace_id"]), (ev["sequence"], UUID(ev["event_id"]))
            if tid not in opening or cand < opening[tid][:2]:
                opening[tid] = (*cand, ev)
        for tid, (_, _, ev) in opening.items():
            if tid in out:  # R14.4: keep trigger, bump last_seen_at
                out[tid] = (*out[tid][:4], at)
                continue
            trig = _model_trigger(ev)
            inv = ev["safe_payload"].get("invariant_id")
            valid = isinstance(inv, str) and 0 < len(inv) <= 128
            inv_id = inv if trig == "invariant_violation" and valid else None
            out[tid] = ("OPEN", trig, inv_id, at, at)
    return out


async def _run(
    engine: AsyncEngine, events: list[dict[str, Any]], batches: list[list[int]]
) -> dict[UUID, tuple[Any, ...]]:
    await truncate_all(engine)
    async with engine.begin() as conn:
        await conn.execute(
            text("INSERT INTO projects (id, name, key_hash) VALUES (:id, 'p', 'h')"),
            {"id": PROJECT},
        )
    sm = async_sessionmaker(engine)
    session: AsyncSession
    for k, batch in enumerate(batches):
        models = EventBatch.model_validate({"events": [events[i] for i in batch]})
        async with sm() as session, session.begin():
            await ingest(session, PROJECT, models.events, NOW + timedelta(seconds=k))
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT trace_id, status, trigger, invariant_id, opened_at, "
                "last_seen_at FROM incidents WHERE project_id = :p"
            ),
            {"p": PROJECT},
        )
        return {r.trace_id: tuple(r)[1:] for r in rows}


# Property 10: CP-10 Incident Trigger Correctness (prop_incident_trigger)
# **Validates: Requirements 14.2, 14.4, 14.5**
@settings(deadline=None)
@given(scenario=_scenario())
def test_prop_incident_trigger(pg_engine: AsyncEngine, scenario: Scenario) -> None:
    events, batches = scenario
    actual = asyncio.run(_run(pg_engine, events, batches))
    expected = _model(events, batches)
    # Exactly one incident iff the trace has >= 1 trigger (unique key + model).
    triggered = {UUID(e["trace_id"]) for e in events if _model_trigger(e)}
    assert set(actual) == triggered
    assert actual == expected


# Feature: business-invariant-engine, Property 4: One incident per violated trace
# **Validates: Requirements 3.1, 3.2, 3.3, 3.5, 3.6**
@settings(deadline=None)
@given(scenario=_result_scenario())
def test_prop_violation_single_incident(
    pg_engine: AsyncEngine, scenario: Scenario
) -> None:
    events, batches = scenario
    actual = asyncio.run(_run(pg_engine, events, batches))

    async def stored() -> list[str]:
        async with pg_engine.connect() as conn:
            rows = await conn.execute(text("SELECT event_id FROM events"))
            return [str(r[0]) for r in rows]

    ids = asyncio.run(stored())
    assert sorted(ids) == sorted({events[i]["event_id"] for b in batches for i in b})
    # One incident iff a Confirmed_Violation or Legacy_Violation is present.
    violated = {
        UUID(e["trace_id"])
        for e in events
        if e["type"] == "domain_event"
        and e["operation"] == "invariant_violation"
        and ("result" not in e["safe_payload"] or _model_confirmed(e["safe_payload"]))
    }
    assert set(actual) == violated
    assert actual == _model(events, batches)
