"""Explicit hooks: ``record_event``, ``capture_state``, ``report_invariant_violation``.

Every hook filters by the safe-field schema, redacts, stamps trace fields and
enqueues without blocking. Any failure is swallowed and counted; hooks never
raise into the caller.
"""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from blackbox import context
from blackbox.config import get_sdk
from blackbox.invariants import evaluate
from blackbox.redaction import redact
from blackbox.schema import apply_schema


def _enqueue(
    event_type: str,
    operation: str,
    payload: Mapping[str, Any],
    missing: list[str] | None,
    parent_event_id: UUID | None,
) -> UUID | None:
    """Redact, stamp and enqueue one event; drops and counts on any failure."""
    sdk = get_sdk()
    if sdk is None:
        return None
    try:
        if context.get_trace_id() is None:
            sdk.queue.count_drop()
            return None
        safe_payload = redact(dict(payload))  # DepthExceeded -> except below
        event_id = uuid4()
        event: dict[str, Any] = {
            "event_id": str(event_id),
            "trace_id": str(context.get_trace_id()),
            # taken last so a dropped-before-stamping event leaves no gap
            "sequence": context.next_sequence(),
            "recorded_at": datetime.now(UTC).isoformat(),
            "type": event_type,
            "operation": operation,
            "safe_payload": safe_payload,
            "missing_fields": missing,
            "parent_event_id": str(parent_event_id) if parent_event_id else None,
        }
        return event_id if sdk.queue.enqueue(event) else None  # full: counted
    except Exception:
        sdk.queue.count_drop()
        return None


def _emit_structural(
    event_type: str,
    operation: str,
    payload: Mapping[str, Any],
    parent_event_id: UUID | None = None,
) -> UUID | None:
    """Enqueue a middleware event (request_start/request_end/exception).

    Bypasses the user safe-field schema but still redacts and stamps fields.

    Args:
        event_type: ``request_start``, ``request_end`` or ``exception``.
        operation: Operation label, e.g. ``"POST /checkout"``.
        payload: SDK-built payload (never user data).
        parent_event_id: Optional causing event.

    Returns:
        The new ``event_id``, or ``None`` if dropped.
    """
    return _enqueue(event_type, operation, payload, None, parent_event_id)


def _filter(
    operation: str, payload: Mapping[str, Any]
) -> tuple[dict[str, Any], list[str]] | None:
    sdk = get_sdk()
    assert sdk is not None  # noqa: S101 - callers check first
    return apply_schema(operation, payload, sdk.config.safe_fields)


def _drop() -> None:
    sdk = get_sdk()
    if sdk is not None:
        sdk.queue.count_drop()


def record_event(
    operation: str,
    payload: Mapping[str, Any],
    parent_event_id: UUID | None = None,
) -> UUID | None:
    """Record a ``domain_event`` with schema-filtered, redacted ``payload``.

    Args:
        operation: Operation declared in ``safe_fields``; undeclared is dropped.
        payload: Captured fields; undeclared or wrongly typed ones are omitted.
        parent_event_id: Optional ``event_id`` of the causing event.

    Returns:
        The new ``event_id``, or ``None`` if the event was dropped.
    """
    if get_sdk() is None:
        return None
    try:
        result = _filter(operation, payload)
    except Exception:
        _drop()
        return None
    if result is None:
        _drop()
        return None
    filtered, missing = result
    return _enqueue("domain_event", operation, filtered, missing, parent_event_id)


def capture_state(
    operation: str,
    pre: Mapping[str, Any],
    post: Mapping[str, Any],
    parent_event_id: UUID | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> UUID | None:
    """Record a ``state_snapshot`` with payload ``{"pre", "post"[, "input"]}``.

    Then evaluates the Invariant_Rules registered for ``operation`` on the
    redacted payload and enqueues one Result_Event per applicable rule
    (``invariant_violation`` if ``VIOLATED``, else ``invariant_check``),
    parented to the snapshot.

    Args:
        operation: Operation declared in ``safe_fields``; undeclared is dropped.
        pre: State before the operation; filtered by the operation schema.
        post: State after the operation; filtered by the same schema.
        parent_event_id: Optional ``event_id`` of the causing event.
        inputs: Optional Operation_Input, filtered by
            ``safe_fields["<operation>.input"]`` (none declared: ``{}``).

    Returns:
        The new snapshot ``event_id``, or ``None`` if the event was dropped.
    """
    sdk = get_sdk()
    if sdk is None:
        return None
    try:
        pre_result = _filter(operation, pre)
        post_result = _filter(operation, post)
        in_result: tuple[dict[str, Any], list[str]] | None = None
        if inputs is not None:
            in_result = _filter(f"{operation}.input", inputs) or ({}, [])
    except Exception:
        _drop()
        return None
    if pre_result is None or post_result is None:
        _drop()
        return None
    missing = [f"pre.{f}" for f in pre_result[1]] + [
        f"post.{f}" for f in post_result[1]
    ]
    payload = {"pre": pre_result[0], "post": post_result[0]}
    if in_result is not None:
        payload["input"] = in_result[0]
        missing += [f"input.{f}" for f in in_result[1]]
    snap_id = _enqueue("state_snapshot", operation, payload, missing, parent_event_id)
    rules = sdk.config.invariants.get(operation, ())
    if snap_id is None or not rules:
        return snap_id  # dropped snapshot: no orphan Result_Events
    try:
        redacted = redact(payload)
    except Exception:
        _drop()
        return snap_id
    for rule in rules:
        try:
            r = evaluate(rule, redacted)
            if r is not None:
                violated = r["result"] == "VIOLATED"
                op = "invariant_violation" if violated else "invariant_check"
                _enqueue("domain_event", op, r, None, snap_id)
        except Exception:
            _drop()
    return snap_id


def report_invariant_violation(
    invariant_id: str, details: Mapping[str, Any]
) -> UUID | None:
    """Record a ``domain_event`` with operation ``invariant_violation``.

    ``invariant_id`` is always kept; ``details`` is filtered by the schema
    declared for ``invariant_violation`` (none declared: details dropped).

    Args:
        invariant_id: Identifier of the violated invariant.
        details: Extra fields, filtered by the ``invariant_violation`` schema.

    Returns:
        The new ``event_id``, or ``None`` if the event was dropped.
    """
    if get_sdk() is None:
        return None
    try:
        result = _filter("invariant_violation", details) or ({}, [])
        payload = {**result[0], "invariant_id": str(invariant_id)}
    except Exception:
        _drop()
        return None
    return _enqueue("domain_event", "invariant_violation", payload, result[1], None)
