"""Read API response and query schemas (R2-R8)."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

Trigger = Literal["exception", "http_5xx", "invariant_violation"]
Completeness = Literal["complete", "incomplete"]


class Page[T](BaseModel):
    items: list[T]
    next_cursor: str | None


class TraceSummary(BaseModel):
    id: UUID
    started_at: datetime | None
    ended_at: datetime | None
    last_received_at: datetime
    status: int | None
    completeness: Completeness
    anomalies: list[str]
    out_of_order_count: int
    event_count: int
    incident_id: UUID | None
    method: str | None
    route: str | None
    status_code: int | None
    duration_ms: int | None


class IncidentItem(BaseModel):
    id: UUID
    trace_id: UUID
    status: Literal["OPEN"]
    trigger: Trigger
    invariant_id: str | None
    opened_at: datetime
    last_seen_at: datetime
    method: str | None
    route: str | None
    status_code: int | None
    completeness: Completeness


class IncidentDetail(IncidentItem):
    trace: TraceSummary


class EventView(BaseModel):
    event_id: UUID
    sequence: int
    type: str
    operation: str
    safe_payload: dict[str, Any]
    missing_fields: list[str]
    parent_event_id: UUID | None
    recorded_at: datetime
    received_at: datetime


class EventsResponse(BaseModel):
    items: list[EventView]
    truncated: bool


class SnapshotView(BaseModel):
    event_id: UUID
    sequence: int
    operation: str
    pre: dict[str, Any]
    post: dict[str, Any]
    missing_fields: list[str]


class StateResponse(BaseModel):
    items: list[SnapshotView]
    truncated: bool


class IncidentCounts(BaseModel):
    exception: int
    http_5xx: int
    invariant_violation: int


class ProjectInfo(BaseModel):
    name: str
    is_demo: bool


class Overview(BaseModel):
    project: ProjectInfo
    traces_total: int
    incidents_total: int
    events_total: int
    traces_24h: int
    incidents_24h: int
    events_24h: int
    incomplete_traces: int
    incidents_by_trigger: IncidentCounts
    latest_event_at: datetime | None


Limit = Annotated[int, Field(ge=1, le=100)]
Cursor = Annotated[str, StringConstraints(max_length=256)]
SearchText = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
]


class IncidentQuery(BaseModel):
    # since < until is checked in the handler so the 422 detail is exact (design).
    model_config = ConfigDict(extra="forbid")

    limit: Limit = 25
    cursor: Cursor | None = None
    trigger: Trigger | None = None
    completeness: Completeness | None = None
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    q: SearchText | None = None


class TraceQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: Limit = 25
    cursor: Cursor | None = None
    completeness: Completeness | None = None
    status_class: Literal["2xx", "3xx", "4xx", "5xx", "none"] | None = None
    has_incident: bool | None = None


Range = Literal["24h", "7d"]


class ActivityQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")

    range: Range = "24h"


class Point(BaseModel):
    t: AwareDatetime
    count: int


class LatencyPoint(BaseModel):
    t: AwareDatetime
    p50: float | None
    p95: float | None
    count: int


class StatusClassCounts(BaseModel):
    x1xx: int = Field(alias="1xx")
    x2xx: int = Field(alias="2xx")
    x3xx: int = Field(alias="3xx")
    x4xx: int = Field(alias="4xx")
    x5xx: int = Field(alias="5xx")
    none: int


class VerdictCounts(BaseModel):
    VERIFIED: int
    NOT_VERIFIED: int
    INCONCLUSIVE: int


class Activity(BaseModel):
    range: Range
    bucket_seconds: int
    start: AwareDatetime
    end: AwareDatetime
    requests: list[Point]
    incidents: list[Point]
    traces_total: int
    incidents_total: int
    traces_with_incident: int
    status_classes: StatusClassCounts
    latency: list[LatencyPoint]
    latency_overall: LatencyPoint
    verdicts: VerdictCounts


class NoQuery(BaseModel):
    """Endpoints without query parameters: any parameter is unknown."""

    model_config = ConfigDict(extra="forbid")
