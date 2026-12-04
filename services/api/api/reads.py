"""Read API (R2-R8). GET only; every query is filtered by the reader's project_id."""

import base64
import json
import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import (
    Float,
    Select,
    and_,
    case,
    cast,
    func,
    literal_column,
    select,
    text,
    true,
    tuple_,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.auth import require_reader
from api.errors import ApiError
from api.ingestion import _status_code
from api.schemas.reads import (
    Activity,
    ActivityQuery,
    Cursor,
    EventsResponse,
    EventView,
    IncidentCounts,
    IncidentDetail,
    IncidentItem,
    LatencyPoint,
    Limit,
    NoQuery,
    Overview,
    Page,
    Point,
    ProjectInfo,
    SnapshotView,
    StateResponse,
    StatusClassCounts,
    TraceSummary,
    VerdictCounts,
)
from api.tables import events, incidents, projects, traces, verifications
from api.timeline import get_timeline

router = APIRouter()

Reader = Annotated[UUID, Depends(require_reader)]
NoParams = Annotated[NoQuery, Query()]


def _not_found() -> ApiError:
    # Same body for unknown and foreign ids (R1.9).
    return ApiError(404, "not_found", "Resource not found")


# Request_End: the highest (sequence, event_id) request_end of the trace.
_end_payload = (
    select(events.c.safe_payload)
    .where(
        events.c.project_id == traces.c.project_id,
        events.c.trace_id == traces.c.id,
        events.c.type == "request_end",
    )
    .order_by(events.c.sequence.desc(), events.c.event_id.desc())
    .limit(1)
    .lateral("re")
)


def _summary_select(project_id: UUID) -> Select[Any]:
    """Trace summary columns plus the Request_End payload, scoped to one project."""
    event_count = (
        select(func.count())
        .where(
            events.c.project_id == traces.c.project_id,
            events.c.trace_id == traces.c.id,
        )
        .scalar_subquery()
    )
    return (
        select(
            traces.c.id,
            traces.c.started_at,
            traces.c.ended_at,
            traces.c.last_received_at,
            traces.c.status,
            traces.c.completeness,
            traces.c.anomalies,
            traces.c.out_of_order_count,
            event_count.label("event_count"),
            incidents.c.id.label("incident_id"),
            _end_payload.c.safe_payload.label("end_payload"),
        )
        .select_from(
            traces.outerjoin(
                incidents,
                and_(
                    incidents.c.project_id == traces.c.project_id,
                    incidents.c.trace_id == traces.c.id,
                ),
            ).outerjoin(_end_payload, true())
        )
        .where(traces.c.project_id == project_id)
    )


def _request_end_fields(payload: Any) -> dict[str, Any]:
    """Type-check client-supplied Request_End fields; anything malformed is None."""
    p = payload if isinstance(payload, dict) else {}
    method, route, duration = p.get("method"), p.get("route"), p.get("duration_ms")
    return {
        "method": method if isinstance(method, str) else None,
        "route": route if isinstance(route, str) else None,
        "status_code": _status_code(p),
        "duration_ms": duration if type(duration) is int and duration >= 0 else None,
    }


def _summary(row: Any) -> TraceSummary:
    return TraceSummary(
        id=row.id,
        started_at=row.started_at,
        ended_at=row.ended_at,
        last_received_at=row.last_received_at,
        status=row.status,
        completeness=row.completeness,
        anomalies=list(row.anomalies),
        out_of_order_count=row.out_of_order_count,
        event_count=row.event_count,
        incident_id=row.incident_id,
        **_request_end_fields(row.end_payload),
    )


async def _first(request: Request, stmt: Select[Any]) -> Any:
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        row = (await session.execute(stmt)).first()
    if row is None:
        raise _not_found()
    return row


@router.get("/overview")
async def get_overview(request: Request, project_id: Reader, _q: NoParams) -> Overview:
    now: datetime = request.app.state.clock.now()
    day_ago = now - timedelta(hours=24)

    def last_24h(col: Any) -> Any:
        return func.count().filter(col.between(day_ago, now))

    def where_trigger(name: str) -> Any:
        return func.count().filter(incidents.c.trigger == name)

    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        project = (
            await session.execute(
                select(projects.c.name, projects.c.is_demo).where(
                    projects.c.id == project_id
                )
            )
        ).one()
        t = (
            await session.execute(
                select(
                    func.count().label("total"),
                    last_24h(traces.c.last_received_at).label("day"),
                    func.count()
                    .filter(traces.c.completeness == "incomplete")
                    .label("incomplete"),
                ).where(traces.c.project_id == project_id)
            )
        ).one()
        i = (
            await session.execute(
                select(
                    func.count().label("total"),
                    last_24h(incidents.c.opened_at).label("day"),
                    where_trigger("exception").label("exception"),
                    where_trigger("http_5xx").label("http_5xx"),
                    where_trigger("invariant_violation").label("invariant_violation"),
                ).where(incidents.c.project_id == project_id)
            )
        ).one()
        e = (
            await session.execute(
                select(
                    func.count().label("total"),
                    last_24h(events.c.received_at).label("day"),
                    func.max(events.c.received_at).label("latest"),
                ).where(events.c.project_id == project_id)
            )
        ).one()
    return Overview(
        project=ProjectInfo(name=project.name, is_demo=project.is_demo),
        traces_total=t.total,
        incidents_total=i.total,
        events_total=e.total,
        traces_24h=t.day,
        incidents_24h=i.day,
        events_24h=e.day,
        incomplete_traces=t.incomplete,
        incidents_by_trigger=IncidentCounts(
            exception=i.exception,
            http_5xx=i.http_5xx,
            invariant_violation=i.invariant_violation,
        ),
        latest_event_at=e.latest,
    )


_RANGES = {"24h": (24, 3600), "7d": (28, 6 * 3600)}  # (bucket count, bucket seconds)
_STATUS_CLASSES = ("1xx", "2xx", "3xx", "4xx", "5xx", "none")
_VERDICTS = ("VERIFIED", "NOT_VERIFIED", "INCONCLUSIVE")

# Same rule as _request_end_fields: only a non-negative JSON integer is a duration.
_duration = events.c.safe_payload["duration_ms"]
_duration_ms = case(
    (
        and_(
            func.jsonb_typeof(_duration) == "number",
            _duration.astext.regexp_match("^[0-9]+$"),
        ),
        cast(_duration.astext, Float),
    )
)
_p50 = func.percentile_cont(0.5).within_group(_duration_ms)
_p95 = func.percentile_cont(0.95).within_group(_duration_ms)


def _bucket(col: Any, size: int) -> Any:
    """``col`` floored to ``size`` seconds since the epoch (UTC)."""
    stride: Any = literal_column(f"interval '{size} seconds'")  # constant, not input
    return func.date_bin(stride, col, literal_column("timestamptz '1970-01-01Z'"))


@router.get("/overview/activity")
async def get_activity(
    request: Request, project_id: Reader, q: Annotated[ActivityQuery, Query()]
) -> Activity:
    count, size = _RANGES[q.range]
    now: datetime = request.app.state.clock.now()
    last = datetime.fromtimestamp(now.timestamp() // size * size, UTC)
    starts = [last - timedelta(seconds=size * i) for i in range(count - 1, -1, -1)]
    start, end = starts[0], last + timedelta(seconds=size)

    def window(col: Any) -> Any:
        # now < end, so this only drops future-stamped rows (Req 8).
        return and_(col >= start, col <= now)

    status_class = case(
        (traces.c.status.is_(None), "none"),
        else_=func.concat(traces.c.status // 100, "xx"),
    )
    trace_stmt = (
        select(
            _bucket(traces.c.last_received_at, size).label("t"),
            status_class.label("cls"),
            (incidents.c.id.is_not(None)).label("has_incident"),
            func.count().label("n"),
        )
        .select_from(
            traces.outerjoin(
                incidents,
                and_(
                    incidents.c.project_id == traces.c.project_id,
                    incidents.c.trace_id == traces.c.id,
                ),
            )
        )
        .where(traces.c.project_id == project_id, window(traces.c.last_received_at))
        .group_by(text("1"), text("2"), text("3"))
    )
    incident_stmt = (
        select(_bucket(incidents.c.opened_at, size).label("t"), func.count())
        .where(incidents.c.project_id == project_id, window(incidents.c.opened_at))
        .group_by(text("1"))
    )
    latency_where = (
        events.c.project_id == project_id,
        events.c.type == "request_end",
        window(events.c.received_at),
    )
    latency_stmt = (
        select(
            _bucket(events.c.received_at, size).label("t"),
            _p50,
            _p95,
            func.count(_duration_ms),
        )
        .where(*latency_where)
        .group_by(text("1"))
    )
    overall_stmt = select(_p50, _p95, func.count(_duration_ms)).where(*latency_where)
    verdict_stmt = (
        select(verifications.c.verdict, func.count())
        .where(
            verifications.c.project_id == project_id,
            window(verifications.c.created_at),
        )
        .group_by(verifications.c.verdict)
    )

    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        trace_rows = (await session.execute(trace_stmt)).all()
        incident_rows = (await session.execute(incident_stmt)).all()
        latency_rows = (await session.execute(latency_stmt)).all()
        overall = (await session.execute(overall_stmt)).one()
        verdict_rows = (await session.execute(verdict_stmt)).all()

    requests = dict.fromkeys(starts, 0)
    classes = dict.fromkeys(_STATUS_CLASSES, 0)
    with_incident = 0
    for t, cls, has_incident, n in trace_rows:
        requests[t] += n
        classes[cls] += n
        with_incident += n if has_incident else 0
    incident_counts = dict.fromkeys(starts, 0)
    for t, n in incident_rows:
        incident_counts[t] += n
    latency = {t: LatencyPoint(t=t, p50=None, p95=None, count=0) for t in starts}
    for t, p50, p95, n in latency_rows:
        latency[t] = LatencyPoint(t=t, p50=p50, p95=p95, count=n)
    verdicts = dict.fromkeys(_VERDICTS, 0) | {v: n for v, n in verdict_rows}

    return Activity(
        range=q.range,
        bucket_seconds=size,
        start=start,
        end=end,
        requests=[Point(t=t, count=n) for t, n in requests.items()],
        incidents=[Point(t=t, count=n) for t, n in incident_counts.items()],
        traces_total=sum(requests.values()),
        incidents_total=sum(incident_counts.values()),
        traces_with_incident=with_incident,
        status_classes=StatusClassCounts.model_validate(classes),
        latency=list(latency.values()),
        latency_overall=LatencyPoint(
            t=start, p50=overall[0], p95=overall[1], count=overall[2]
        ),
        verdicts=VerdictCounts.model_validate(verdicts),
    )


@router.get("/traces/{trace_id}")
async def get_trace(
    request: Request, trace_id: UUID, project_id: Reader, _q: NoParams
) -> TraceSummary:
    row = await _first(
        request, _summary_select(project_id).where(traces.c.id == trace_id)
    )
    return _summary(row)


_MAX_EVENTS = 1000


async def _timeline(
    request: Request, project_id: UUID, trace_id: UUID
) -> tuple[list[Any], bool]:
    """Up to 1000 timeline rows of an owned trace and whether more exist; 404 if
    the trace is not the reader's (R7.4, R7.5, R8.3)."""
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        owned = await session.scalar(
            select(traces.c.id).where(
                traces.c.project_id == project_id, traces.c.id == trace_id
            )
        )
        if owned is None:
            raise _not_found()
        rows = await get_timeline(session, project_id, trace_id, _MAX_EVENTS + 1)
    return rows[:_MAX_EVENTS], len(rows) > _MAX_EVENTS


def _snapshot_side(payload: Any, key: str) -> dict[str, Any]:
    """``payload[key]`` if it is an object, else ``{}`` (R8.2)."""
    side = payload.get(key) if isinstance(payload, dict) else None
    return side if isinstance(side, dict) else {}


@router.get("/traces/{trace_id}/events")
async def get_events(
    request: Request, trace_id: UUID, project_id: Reader, _q: NoParams
) -> EventsResponse:
    rows, truncated = await _timeline(request, project_id, trace_id)
    items = [EventView.model_validate(r, from_attributes=True) for r in rows]
    return EventsResponse(items=items, truncated=truncated)


@router.get("/traces/{trace_id}/state")
async def get_state(
    request: Request, trace_id: UUID, project_id: Reader, _q: NoParams
) -> StateResponse:
    rows, truncated = await _timeline(request, project_id, trace_id)
    items = [
        SnapshotView(
            event_id=r.event_id,
            sequence=r.sequence,
            operation=r.operation,
            pre=_snapshot_side(r.safe_payload, "pre"),
            post=_snapshot_side(r.safe_payload, "post"),
            missing_fields=r.missing_fields,
        )
        for r in rows
        if r.type == "state_snapshot"
    ]
    return StateResponse(items=items, truncated=truncated)


@router.get("/incidents/{id}")
async def get_incident(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    project_id: Reader,
    _q: NoParams,
) -> IncidentDetail:
    stmt = (
        _summary_select(project_id)
        .add_columns(
            incidents.c.status.label("i_status"),
            incidents.c.trigger,
            incidents.c.invariant_id,
            incidents.c.opened_at,
            incidents.c.last_seen_at,
        )
        .where(incidents.c.project_id == project_id, incidents.c.id == id)
    )
    row = await _first(request, stmt)
    trace = _summary(row)
    return IncidentDetail(
        id=row.incident_id,
        trace_id=row.id,
        status=row.i_status,
        trigger=row.trigger,
        invariant_id=row.invariant_id,
        opened_at=row.opened_at,
        last_seen_at=row.last_seen_at,
        method=trace.method,
        route=trace.route,
        status_code=trace.status_code,
        completeness=trace.completeness,
        trace=trace,
    )


_CURSOR_CHARS = re.compile(r"[A-Za-z0-9_-]{1,256}")


def encode_cursor(ts: datetime, row_id: UUID) -> str:
    """Opaque keyset cursor: unpadded base64url of ``[iso_ts, uuid]`` (R2.4)."""
    raw = json.dumps([ts.isoformat(), str(row_id)], separators=(",", ":"))
    return base64.urlsafe_b64encode(raw.encode()).decode().rstrip("=")


def _invalid_cursor() -> ApiError:
    detail = {"event_index": None, "field": "cursor", "reason": "invalid_cursor"}
    return ApiError(422, "validation_error", "Request validation failed", [detail])


def decode_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Inverse of ``encode_cursor``; any malformed input is a 422 (R2.2)."""
    if not _CURSOR_CHARS.fullmatch(cursor):
        raise _invalid_cursor()
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        value = json.loads(base64.urlsafe_b64decode(padded))
        if not (
            isinstance(value, list)
            and len(value) == 2
            and all(isinstance(v, str) for v in value)
        ):
            raise ValueError
        ts = datetime.fromisoformat(value[0])
        if ts.tzinfo is None:
            raise ValueError
        return ts, UUID(value[1])
    except ValueError:  # covers binascii, JSON and Unicode decode errors
        raise _invalid_cursor() from None


class IncidentListQuery(BaseModel):
    # Phase 1: filters arrive in task 13.1 (IncidentQuery); until then they are 422.
    model_config = ConfigDict(extra="forbid")

    limit: Limit = 25
    cursor: Cursor | None = None


@router.get("/incidents")
async def list_incidents(
    request: Request,
    project_id: Reader,
    q: Annotated[IncidentListQuery, Query()],
) -> Page[IncidentItem]:
    stmt = (
        select(
            incidents.c.id,
            incidents.c.trace_id,
            incidents.c.status,
            incidents.c.trigger,
            incidents.c.invariant_id,
            incidents.c.opened_at,
            incidents.c.last_seen_at,
            traces.c.completeness,
            _end_payload.c.safe_payload.label("end_payload"),
        )
        .select_from(
            incidents.join(
                traces,
                and_(
                    traces.c.project_id == incidents.c.project_id,
                    traces.c.id == incidents.c.trace_id,
                ),
            ).outerjoin(_end_payload, true())
        )
        .where(incidents.c.project_id == project_id)
        .order_by(incidents.c.opened_at.desc(), incidents.c.id.desc())
        .limit(q.limit + 1)
    )
    if q.cursor is not None:
        c_ts, c_id = decode_cursor(q.cursor)
        keyset = tuple_(incidents.c.opened_at, incidents.c.id)
        stmt = stmt.where(keyset < tuple_(c_ts, c_id))
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        rows = (await session.execute(stmt)).all()
    page = rows[: q.limit]
    items = [
        IncidentItem(
            id=r.id,
            trace_id=r.trace_id,
            status=r.status,
            trigger=r.trigger,
            invariant_id=r.invariant_id,
            opened_at=r.opened_at,
            last_seen_at=r.last_seen_at,
            completeness=r.completeness,
            **_request_end_fields(r.end_payload),
        )
        for r in page
    ]
    last = page[-1] if len(rows) > q.limit else None
    next_cursor = encode_cursor(last.opened_at, last.id) if last else None
    return Page[IncidentItem](items=items, next_cursor=next_cursor)
