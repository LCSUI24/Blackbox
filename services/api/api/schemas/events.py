"""Inbound event batch schemas for ``POST /api/v1/events/batch`` (R11.1, R11.6)."""

import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any
from uuid import UUID

from blackbox.redaction import DepthExceeded, redact
from pydantic import AfterValidator, AwareDatetime, BaseModel, ConfigDict, Field
from pydantic_core import PydanticCustomError

MAX_PAYLOAD_BYTES = 32 * 1024


class EventType(StrEnum):
    request_start = "request_start"
    domain_event = "domain_event"
    state_snapshot = "state_snapshot"
    exception = "exception"
    request_end = "request_end"


def _has_nul(value: Any) -> bool:
    if isinstance(value, str):
        return "\x00" in value
    if isinstance(value, dict):
        return any(_has_nul(k) or _has_nul(v) for k, v in value.items())
    if isinstance(value, list):
        return any(_has_nul(v) for v in value)
    return False


def _no_nul[T](value: T) -> T:
    # PostgreSQL TEXT and JSONB reject U+0000; refuse it here instead of a 500.
    if _has_nul(value):
        raise PydanticCustomError("contains_nul", "contains NUL character")
    return value


def _check_payload(payload: dict[str, Any]) -> dict[str, Any]:
    # Error messages are fixed strings: never echo payload values (R11.8).
    try:
        redact(payload)  # same depth rule as the SDK: 16 levels pass, 17 fail
    except DepthExceeded:
        raise PydanticCustomError("payload_too_deep", "payload too deep") from None
    _no_nul(payload)  # after the depth check, so recursion is bounded
    size = len(json.dumps(payload, separators=(",", ":")).encode())
    if size > MAX_PAYLOAD_BYTES:
        raise PydanticCustomError("payload_too_large", "payload too large")
    return payload


def _to_utc(value: datetime) -> datetime:
    return value.astimezone(UTC)


class InboundEvent(BaseModel):
    """One SDK event; unknown fields (incl. ``project_id``) are rejected."""

    model_config = ConfigDict(extra="forbid")

    event_id: UUID
    trace_id: UUID
    sequence: int = Field(ge=1)
    recorded_at: Annotated[AwareDatetime, AfterValidator(_to_utc)]
    type: EventType
    operation: Annotated[str, AfterValidator(_no_nul)] = Field(
        min_length=1, max_length=128
    )
    safe_payload: Annotated[dict[str, Any], AfterValidator(_check_payload)] = Field(
        default_factory=dict
    )
    missing_fields: Annotated[list[str], AfterValidator(_no_nul)] | None = None
    parent_event_id: UUID | None = None


class EventBatch(BaseModel):
    """Request body ``{"events": [...]}`` with 1 to 100 events."""

    model_config = ConfigDict(extra="forbid")

    events: list[InboundEvent] = Field(min_length=1, max_length=100)
