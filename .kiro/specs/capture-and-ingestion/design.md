# Design Document — capture-and-ingestion

## Overview

The capture-and-ingestion feature is the foundation layer of the BlackBox platform. It covers everything from the moment a FastAPI request enters the checkout demo application to the moment a correlated, redacted event record lands in PostgreSQL and an incident row is opened. No AI analysis, no replay, and no frontend rendering are part of this design.

The feature has seven logical layers that must work together without any coupling in the wrong direction:

1. **Checkout demo** (R1, R2, R3) — a buggy and a fixed FastAPI application that expose `POST /checkout` and demonstrate the balance-invariant violation. The only behavioral difference lives in one function so the later replay spec can swap it.
2. **SDK middleware** (R4, R6) — a pure ASGI middleware that wraps every request, generates a trace ID, and emits `request_start` and `request_end` (and an `exception` event on an unhandled error) without ever altering the application response.
3. **SDK hooks** (R5, R6) — explicit `record_event`, `capture_state` and `report_invariant_violation` callables used inside endpoint handlers to record domain state changes.
4. **Event queue and batch sender** (R8) — a bounded in-process buffer and a background sender that delivers batches to the collector over HTTPS without blocking the request thread.
5. **Redaction pipeline** (R7, R9, R10) — a two-pass filter: SDK-side per-operation safe-field schema (keeps only declared fields of the declared type) plus the shared recursive forbidden-key removal, then the same forbidden-key removal again on the server.
6. **Collector API** (R11, R12, R13, R16) — the authenticated `POST /api/v1/events/batch` endpoint that validates, deduplicates, enforces isolation, and persists events in one transaction.
7. **Incident detector and trace integrity** (R14, R15) — logic inside the ingestion path that opens one `incidents` row per `(project_id, trace_id)` on any of the three triggers, and recomputes trace completeness and anomalies from the stored event set.

This document is scoped to the `db`, `api` and `checkout-demo` services only. Replay and dashboard concerns are summarized in **Out of scope / later specs** at the end.

---

## Architecture

```mermaid
flowchart TD
    subgraph checkout_demo["examples/checkout-demo/"]
        APP["app.py (factory)\nCHECKOUT_VARIANT selects service"]
        BUGGY["buggy/service.py\n(debit commit, then order INSERT)"]
        FIXED["fixed/service.py\n(one atomic transaction)"]
        APP --> BUGGY
        APP --> FIXED
    end

    subgraph sdk["packages/blackbox-sdk/"]
        MW["BlackBoxMiddleware\n(pure ASGI, wraps send)"]
        CTX["TraceContext\n(contextvars)"]
        HOOKS["record_event()\ncapture_state()\nreport_invariant_violation()"]
        SCHEMA1["Safe-field schema filter\n(per-operation {field: type})"]
        REDACT1["redact() (shared module)"]
        QUEUE["EventQueue\n(bounded, 1000 events)"]
        SENDER["BatchSender\n(background thread)"]
    end

    subgraph api["services/api/"]
        SIZE["Body size guard (1 MiB → 413)"]
        AUTH["Auth: SHA-256 + compare_digest\n→ project_id"]
        RL["Rate limiter (in-process sliding window)"]
        VAL["Pydantic v2 (extra=forbid)"]
        REDACT2["redact() (same SDK module)"]
        OWN["Ownership / trace-conflict check (409)"]
        ING["Ingestion writer (one transaction)\ntrace upsert + event insert + completeness"]
        INCIDENT["Incident detector\n(3 triggers, upsert)"]
        RETAIN["Retention task (hourly)"]
    end

    subgraph db["PostgreSQL 16"]
        PROJECTS[("projects")]
        TRACES[("traces")]
        EVENTS[("events")]
        INCIDENTS[("incidents")]
    end

    BUGGY -->|ASGI| MW
    FIXED -->|ASGI| MW
    MW --> CTX
    MW --> HOOKS
    HOOKS --> SCHEMA1
    SCHEMA1 --> REDACT1
    REDACT1 --> QUEUE
    MW --> QUEUE
    QUEUE --> SENDER
    SENDER -->|"POST /api/v1/events/batch\nAuthorization: Bearer <key>\nHTTPS"| SIZE
    SIZE --> AUTH
    AUTH --> RL
    RL --> VAL
    VAL --> REDACT2
    REDACT2 --> OWN
    OWN --> ING
    ING --> TRACES
    ING --> EVENTS
    ING --> INCIDENT
    INCIDENT --> INCIDENTS
    AUTH -->|"key_hash lookup"| PROJECTS
    RETAIN --> TRACES
```

### Redaction pipeline — two-pass detail

```
Handler calls capture_state("checkout", pre={...}, post={...})
        │
        ▼
[Pass 1a — SDK safe-field schema filter]   (R5.2, R7)
  schema = safe_fields["checkout"]            # {field: type}
  operation not in safe_fields → drop event, drop_counter += 1
  for each declared field:
    present and type matches (bool != int/float) → keep
    absent or wrong type → omit, append path to missing_fields
        │
        ▼
[Pass 1b — SDK redact(), shared module]     (R9)
  recursive forbidden-key removal; depth > 16 → drop event, drop_counter += 1
        │
        ▼
[EventQueue enqueue]  (non-blocking; full → drop + count)
        │
        ▼
[BatchSender → POST /api/v1/events/batch]
        │
        ▼
[Pass 2 — Server redact(), SAME module]     (R10)
  recursive forbidden-key removal on every event's safe_payload
  before any DB write; raw payload never logged or persisted
        │
        ▼
[Persist redacted safe_payload to events.safe_payload (JSONB)]
```

The SDK drops a too-deep payload (R9.3). The API applies a stricter rule: a payload whose nesting exceeds 16 is a **validation failure (422)**, not a silent drop, because the API is a trust boundary and must reject malformed batches wholesale (R11.6, R11.7). This is the one consistent depth rule: **SDK drops; API rejects the batch.**

---

## Components and Interfaces

### Checkout demo (R1, R2, R3)

Ponytail: the two variants differ in exactly one function. Shared files live at `examples/checkout-demo/`:

- `app.py` — FastAPI app factory. Reads `CHECKOUT_VARIANT` (`buggy` | `fixed`), imports the matching `service.checkout`, installs `BlackBoxMiddleware`, and defines the `POST /checkout` route whose handler calls the selected service and returns its result.
- `db.py` — per-run SQLite path, `seed_user(balance=500_000)` with fixed UUID `00000000-0000-0000-0000-000000000001`, `read_balance`, `count_orders`, connection helper. Isolated from the platform PostgreSQL by construction (separate file, no shared creds).
- `failure.py` — `fail_order_insert` fixture flag with `enable()`/`disable()`; when enabled, the order INSERT raises `OrderInsertError` deterministically (R3).
- `buggy/service.py`, `fixed/service.py` — only the `checkout` function.

The route handler is shared and catches the deterministic failure so the app returns a handled HTTP 500 (R1.3, R2.3):

```python
# examples/checkout-demo/app.py (handler extract)
@app.post("/checkout")
async def checkout_route(body: CheckoutBody):
    pre = {"balance": read_balance(body.user_id), "order_count": count_orders(body.user_id)}
    try:
        checkout(body.user_id, body.amount)      # variant-specific
        status = 200
    except OrderInsertError:
        status = 500
    post = {"balance": read_balance(body.user_id), "order_count": count_orders(body.user_id)}
    capture_state("checkout", pre=pre, post=post)  # R1.8 / R2.8
    return JSONResponse({"ok": status == 200}, status_code=status)
```

```python
# examples/checkout-demo/buggy/service.py
def checkout(user_id: str, amount: int) -> None:
    with connect() as db:
        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, user_id))
        db.commit()                 # debit committed BEFORE the order insert
    with connect() as db:
        insert_order(db, user_id, amount)   # raises OrderInsertError when enabled; debit stays
        db.commit()
```

```python
# examples/checkout-demo/fixed/service.py
def checkout(user_id: str, amount: int) -> None:
    with connect() as db:           # one transaction; rollback restores the balance
        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?", (amount, user_id))
        insert_order(db, user_id, amount)   # raises before commit → full rollback
        db.commit()
```

Keeping the sole difference in `checkout()` lets the later replay spec bundle both `service.py` files and swap one import.

### SDK middleware (R4) — pure ASGI, status capture, always emits request_end

```python
# packages/blackbox-sdk/blackbox/middleware.py
import time
import uuid
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from blackbox.context import set_trace, reset_trace
from blackbox.exceptions import sanitize_exception

class BlackBoxMiddleware:
    def __init__(self, app: ASGIApp, *, sdk: "BlackBoxSDK") -> None:
        self.app = app
        self.sdk = sdk

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        trace_id = uuid.uuid4()
        token = set_trace(trace_id)
        start = time.monotonic()
        status_holder = {"code": None}
        started = {"flag": False}

        async def wrapped_send(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
                started["flag"] = True
            await send(message)      # always forwarded unchanged (R4.8)

        self._safe(self.sdk.enqueue_middleware_event, "request_start", trace_id,
                   operation=self._op(scope), safe_payload={})
        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            self._safe(self.sdk.enqueue_middleware_event, "exception", trace_id,
                       operation=self._op(scope),
                       safe_payload=sanitize_exception(exc))   # R9.5
            self._emit_end(scope, trace_id, start,
                           status_holder["code"] or 500, started["flag"])  # R4.7
            reset_trace(token)
            raise                    # bare re-raise, same object (R4.7)
        self._emit_end(scope, trace_id, start, status_holder["code"] or 500, started["flag"])
        reset_trace(token)

    def _emit_end(self, scope, trace_id, start, status, started) -> None:
        route = scope.get("route")
        template = getattr(route, "path", None) if route else None
        self._safe(self.sdk.enqueue_middleware_event, "request_end", trace_id,
                   operation=self._op(scope),
                   safe_payload={"method": scope.get("method"),
                                 "route": template or "<unmatched>",   # R4.4
                                 "status_code": status,
                                 "duration_ms": int((time.monotonic() - start) * 1000)})

    @staticmethod
    def _op(scope) -> str:
        return f"{scope.get('method')} {getattr(scope.get('route'), 'path', '<unmatched>')}"

    def _safe(self, fn, *args, **kwargs) -> None:
        """Any SDK failure is swallowed and counted; request/response untouched (R4.9)."""
        try:
            fn(*args, **kwargs)
        except Exception:
            self.sdk.queue.count_drop()
```

`_safe` wraps every instrumentation call (R4.9). The resolved path is never recorded; only `scope["route"].path` or `"<unmatched>"` (R4.4). `request_end` is emitted on both the success and exception paths (R4.6, R4.7). When the queue is full, `enqueue` itself counts the drop (R4.10).

### SDK hooks (R5)

```python
# packages/blackbox-sdk/blackbox/hooks.py  (return event_id or None)
def record_event(operation, payload, parent_event_id=None) -> UUID | None:
    return _emit("domain_event", operation, payload, parent_event_id)

def capture_state(operation, pre, post, parent_event_id=None) -> UUID | None:
    return _emit("state_snapshot", operation, {"pre": pre, "post": post}, parent_event_id)

def report_invariant_violation(invariant_id, details) -> UUID | None:
    payload = {"invariant_id": invariant_id, **details}
    return _emit("domain_event", "invariant_violation", payload, None)
```

`_emit` reads `trace_id`/next sequence from `TraceContext` (R5.4); if there is no active trace it drops and counts (R5.5); it applies the safe-field schema for `operation` (R5.2, R5.3, R7), then `redact()` (R9), then enqueues (full queue → drop and count, R5.6); any internal failure is swallowed, counted and returns `None` (R5.7). For `capture_state` the schema for the operation is applied to both `pre` and `post`, with missing paths recorded as `pre.<field>` / `post.<field>` (R5.2, R7.5). For `invariant_violation`, `invariant_id` is always kept and `details` is filtered by the schema declared for `invariant_violation` (R5.3).

### Safe-field schema filter (R7) and redaction (R9, R10)

```python
# packages/blackbox-sdk/blackbox/schema.py
_TYPES = {"str": str, "int": int, "float": float, "bool": bool}

def apply_schema(operation, payload, safe_fields):
    """Return (filtered_payload, missing_fields) or None if operation undeclared."""
    spec = safe_fields.get(operation)
    if spec is None:
        return None                      # caller drops + counts (R7.2)
    out, missing = {}, []
    for field, typename in spec.items():
        if field not in payload:
            missing.append(field)
            continue
        value, expected = payload[field], _TYPES[typename]
        # bool is a subclass of int; reject it for int/float fields (R7.4)
        if isinstance(value, bool) and expected in (int, float):
            missing.append(field); continue
        if not isinstance(value, expected):
            missing.append(field); continue
        out[field] = value
    return out, missing                  # dropped fields never touch drop_counter (R7.3)
```

```python
# packages/blackbox-sdk/blackbox/redaction.py  (single module; API imports it — R10.2)
_FORBIDDEN = {
    "password", "passwd", "secret", "token", "key", "authorization", "auth",
    "cookie", "session", "credential", "credentials", "credit_card",
    "card_number", "cvv", "ssn", "pin",
}

def _is_forbidden(key: str) -> bool:
    norm = key.lower().replace("-", "_").replace(".", "_").replace(" ", "_")
    if norm in _FORBIDDEN:
        return True
    return any(norm.endswith("_" + w) for w in _FORBIDDEN)   # api_key, access_token, db_password

def redact(obj, _depth=0):
    if _depth > 16:
        raise DepthExceeded                 # SDK drops the event; API maps to 422
    if isinstance(obj, dict):
        return {k: redact(v, _depth + 1) for k, v in obj.items() if not _is_forbidden(k)}
    if isinstance(obj, list):
        return [redact(v, _depth + 1) for v in obj]
    return obj
```

Normalization matches the steering/Forbidden_Key definition exactly (lowercase; `-`, `.`, space → `_`; equals a word or ends with `_word`). This catches `access_token`, `api_key`, `db_password`, `Set-Cookie`, `X-Auth`, `session`, `authorization` at any depth, in dicts and in dicts nested in lists (R9.2, R10.1). `redact()` removes keys only; it never alters a non-forbidden key or its value (CP-2). Removed-key counts are logged, never values (R9.4, R10.5).

### Exception sanitizer (R9.5)

```python
# packages/blackbox-sdk/blackbox/exceptions.py
import os, traceback

def sanitize_exception(exc: BaseException, app_root: str = os.getcwd()) -> dict:
    tb = traceback.extract_tb(exc.__traceback__)
    frame = tb[-1] if tb else None          # the frame that raised
    return {
        "exception_type": type(exc).__name__,
        "file": os.path.relpath(frame.filename, app_root) if frame else None,
        "function": frame.name if frame else None,
        "line": frame.lineno if frame else None,
    }                                        # no str(exc), no args, no locals, no full tb
```

### EventQueue (R8.1, R8.2) and BatchSender (R8.3–R8.10)

The `EventQueue` is a bounded, lock-guarded `SimpleQueue` with capacity default 1000. `enqueue` returns `False` and increments an atomic drop counter when full; it never blocks. `get_drop_count()` reads the counter.

```python
# packages/blackbox-sdk/blackbox/sender.py
import atexit, threading, time, httpx

class BatchSender(threading.Thread):
    def __init__(self, queue, url, project_key, *, interval=1.0):
        super().__init__(daemon=True)
        self.queue, self.url, self.key, self.interval = queue, url, project_key, interval
        self._client = httpx.Client(timeout=5.0)      # one reusable client
        self._stop = threading.Event()
        atexit.register(self._flush)                  # best-effort flush at shutdown

    def run(self):
        while not self._stop.is_set():
            self._flush()
            time.sleep(self.interval)

    def _flush(self):
        events = self.queue.drain(max_items=100)
        if not events:
            return
        try:
            r = self._post(events)
            if r.status_code >= 500:
                r = self._post(events)                # one retry on 5xx (R8.4)
            if r.status_code >= 400:                  # 4xx or failed retry → drop (R8.4, R8.5)
                self.queue.count_drop(len(events))
        except (httpx.ConnectError, httpx.TimeoutException):
            try:
                self._post(events)                    # one retry on connect error (R8.4)
            except Exception:
                self.queue.count_drop(len(events))

    def _post(self, events):
        # logs only status/error class and count, never payload or key (R8.6)
        return self._client.post(self.url, json={"events": events},
                                 headers={"Authorization": f"Bearer {self.key}"})
```

`init(...)` rejects a non-HTTPS collector URL whose host is not `localhost`/`127.0.0.1` unless `allow_insecure_http` (config or `SDK_ALLOW_INSECURE_HTTP=true`) is set (R8.8, R8.10). Only local Compose sets it, for `http://api:8000`.

### Collector endpoint (R11, R12, R16) — pipeline

`POST /api/v1/events/batch`, in order, short-circuiting on the first failure:

1. **Body size guard** before parsing: `Content-Length` or streamed size > 1 MiB → **413** (R11.4).
2. **Auth**: extract bearer token, `SHA-256(token)`, indexed lookup on `projects.key_hash`, `hmac.compare_digest` on the hash; absent header or no match → **401** (R11.2, R11.3).
3. **Rate limit**: in-process sliding window keyed by `project_id`, injectable `Clock`; > 60 batches / 60 s → **429** with `Retry-After` (R11.5). `shortcut: per-replica in-process limiter, fine for single-replica demo; move to PostgreSQL if the API scales out.`
4. **Validate** `EventBatch` with Pydantic v2 `extra="forbid"`; 1–100 events; each event matches the field set (a client `project_id` or any unknown field fails here); `safe_payload` depth ≤ 16 and serialized size ≤ 32 KiB → **422** on any failure (R11.1, R11.6, R11.7).
5. **Redact** every `safe_payload` with the shared `redact()` before any write (R10.1).
6. **Ownership / trace-conflict**: `SELECT id FROM traces WHERE id = ANY(:trace_ids) AND project_id <> :pid`; any row → **409** `trace_conflict`, nothing written (R16.2).
7. **One transaction**: trace upsert → event insert `ON CONFLICT (project_id, event_id) DO NOTHING RETURNING event_id` → completeness/anomaly recompute per touched trace → incident upsert; then **commit** (R11.9, R13.8).
8. **202** `{"accepted": <int>, "duplicates": <int>}`, where `duplicates` counts rows not returned by the insert plus intra-batch repeats (R11.9, R12.3, R12.4).

All error bodies use the shared shape and a custom exception handler strips Pydantic `input`/`ctx`, leaving `{event_index, field, reason}` (R11.8, R10.5). No raw body, payload value or project key is ever logged (R10.5).

There is **no** public project-creation endpoint (R11.13). Projects are provisioned by startup bootstrap (below).

### Bootstrap and key generation (R11.10–R11.12)

On startup (lifespan), if `BLACKBOX_BOOTSTRAP_PROJECT_KEY` is set, the API validates the `bbk_` prefix (missing → refuse to start, log the variable name only, R11.11) and upserts one project keyed by `SHA-256(key)` so repeated starts leave exactly one row (R11.10):

```sql
INSERT INTO projects (id, name, key_hash) VALUES (gen_random_uuid(), :name, :key_hash)
ON CONFLICT (key_hash) DO UPDATE SET name = EXCLUDED.name;
```

`python -m api.keys new` prints one `bbk_` key with 256 bits from `secrets.token_urlsafe(32)` and exits; it never stores the plaintext (R11.12).

### Incident detector (R14) — three triggers, one row, upsert

An `Incident_Trigger` is: an `exception` event (`trigger='exception'`); a `request_end` with `status_code >= 500` (`trigger='http_5xx'`); a `domain_event` with operation `invariant_violation` (`trigger='invariant_violation'`). After events are inserted, for each touched trace the detector finds the earliest-sequence trigger among that trace's stored events and upserts:

```sql
INSERT INTO incidents (id, project_id, trace_id, status, trigger, invariant_id, opened_at, last_seen_at)
VALUES (gen_random_uuid(), :pid, :tid, 'OPEN', :trigger, :invariant_id, :now, :now)
ON CONFLICT (project_id, trace_id) DO UPDATE SET last_seen_at = :now;
```

`DO UPDATE SET last_seen_at` only — `trigger` and `opened_at` stay at the first trigger's values (R14.2, R14.4). `invariant_id` is set from `safe_payload.invariant_id` when the opening trigger is an invariant violation (R14.3). A trace with only 2xx/4xx `request_end` and no exception/invariant event gets no incident (R14.5). The buggy checkout's handled 500 therefore opens exactly one incident with `trigger='http_5xx'` (R1.9).

### Trace integrity (R15)

Completeness and anomalies are recomputed from the stored event set for every touched trace, so arrival order does not affect the result (R15.4, R15.5). `out_of_order_count` and `max_sequence_seen` are updated at insert time from arrival order (R15.6).

```python
# services/api/integrity.py
def recompute(events) -> tuple[str, list[str]]:
    """events: stored rows of one trace: (sequence, type, event_id, parent_event_id)."""
    anomalies, seqs = [], [e.sequence for e in events]
    has_start = any(e.type == "request_start" and e.sequence == 1 for e in events)
    end = next((e for e in events if e.type == "request_end"), None)
    if not has_start:
        anomalies.append("missing_start")
    if end is None:
        anomalies.append("missing_end")
    if len(seqs) != len(set(seqs)):
        anomalies.append("duplicate_sequence")
    if end is not None and set(seqs) != set(range(1, end.sequence + 1)):
        anomalies.append("sequence_gap")
    ids = {e.event_id for e in events}
    if any(e.parent_event_id and e.parent_event_id not in ids for e in events):
        anomalies.append("missing_parent")       # resolved within same project+trace only
    completeness = "complete" if not anomalies else "incomplete"
    return completeness, sorted(set(anomalies))
```

`missing_parent` resolution uses only events of the same project and trace; a parent that matches only another project's event stays unresolved and nothing links across projects (R16.3). `out_of_order_count` is incremented whenever a stored event's sequence is less than the trace's `max_sequence_seen` at the moment it arrives (R15.6).

---

## Data Models

### Pydantic v2 inbound schemas (SDK → collector)

```python
from datetime import datetime
from enum import Enum
from typing import Any
from uuid import UUID
from pydantic import BaseModel, ConfigDict, Field

class EventType(str, Enum):
    request_start = "request_start"
    domain_event = "domain_event"
    state_snapshot = "state_snapshot"
    exception = "exception"
    request_end = "request_end"

class InboundEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")      # client project_id / unknown field → 422 (R11.7)
    event_id: UUID
    trace_id: UUID
    sequence: int = Field(ge=1)
    recorded_at: datetime                           # UTC ISO-8601
    type: EventType
    operation: str = Field(min_length=1, max_length=128)
    safe_payload: dict[str, Any] = Field(default_factory=dict)
    missing_fields: list[str] | None = None
    parent_event_id: UUID | None = None
    # safe_payload depth ≤ 16 and serialized size ≤ 32 KiB enforced by a validator (R11.6)

class EventBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[InboundEvent] = Field(min_length=1, max_length=100)
```

`received_at` is assigned server-side from the injectable `Clock`, never from the client (R6.6). `status_code` is **kept inside `request_end.safe_payload`**, not promoted to an event column: it is only meaningful for one event type, and the incident detector and `traces.status` read it from there. Promoting it would add a mostly-null column to every row (ponytail). `traces.status` is derived from the trace's `request_end` during recompute.

---

## Database Schema

Ponytail: CHECK constraints replace Postgres ENUM types. ENUMs need a migration to add a value and buy nothing here; a `CHECK (col IN (...))` is one line and easy to evolve. All tenant tables are project-scoped with composite keys so a row can never reference another project's row.

```sql
-- Migration 0001_initial_capture_ingestion
CREATE EXTENSION IF NOT EXISTS "pgcrypto";   -- gen_random_uuid()

CREATE TABLE projects (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name        TEXT NOT NULL UNIQUE,
    key_hash    TEXT NOT NULL UNIQUE,            -- SHA-256 hex, indexed by UNIQUE
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE traces (
    project_id         UUID NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    id                 UUID NOT NULL,
    started_at         TIMESTAMPTZ,
    ended_at           TIMESTAMPTZ,
    last_received_at   TIMESTAMPTZ NOT NULL,
    status             INTEGER,                  -- HTTP status from request_end, nullable
    completeness       TEXT NOT NULL DEFAULT 'incomplete'
                       CHECK (completeness IN ('complete', 'incomplete')),
    anomalies          TEXT[] NOT NULL DEFAULT '{}',
    out_of_order_count INTEGER NOT NULL DEFAULT 0,
    max_sequence_seen  INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (project_id, id)
);
-- Reject the same trace UUID across projects so R16.2's 409 is also a DB invariant.
CREATE UNIQUE INDEX uq_traces_id ON traces (id);
CREATE INDEX idx_traces_last_received_at ON traces (last_received_at);  -- retention

CREATE TABLE events (
    project_id      UUID NOT NULL,
    event_id        UUID NOT NULL,
    trace_id        UUID NOT NULL,
    sequence        INTEGER NOT NULL CHECK (sequence >= 1),
    type            TEXT NOT NULL CHECK (type IN
                     ('request_start','domain_event','state_snapshot','exception','request_end')),
    operation       TEXT NOT NULL,
    safe_payload    JSONB NOT NULL DEFAULT '{}',
    missing_fields  JSONB NOT NULL DEFAULT '[]',
    recorded_at     TIMESTAMPTZ NOT NULL,
    received_at     TIMESTAMPTZ NOT NULL,
    parent_event_id UUID,                        -- no FK: late parents allowed (R13.5)
    PRIMARY KEY (project_id, event_id),          -- dedup key (R12.1)
    FOREIGN KEY (project_id, trace_id)
        REFERENCES traces (project_id, id) ON DELETE CASCADE
);
CREATE INDEX idx_events_timeline
    ON events (project_id, trace_id, sequence, received_at, event_id);  -- R13.6, R13.7
CREATE INDEX idx_events_received_at ON events (received_at);

CREATE TABLE incidents (
    id            UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    project_id    UUID NOT NULL,
    trace_id      UUID NOT NULL,
    status        TEXT NOT NULL DEFAULT 'OPEN' CHECK (status IN ('OPEN')),
    trigger       TEXT NOT NULL
                  CHECK (trigger IN ('exception','http_5xx','invariant_violation')),
    invariant_id  TEXT,
    opened_at     TIMESTAMPTZ NOT NULL,
    last_seen_at  TIMESTAMPTZ NOT NULL,
    UNIQUE (project_id, trace_id),
    FOREIGN KEY (project_id, trace_id)
        REFERENCES traces (project_id, id) ON DELETE CASCADE
);
```

The `ON DELETE CASCADE` chain (`projects → traces → events`, `traces → incidents`) lets retention delete a trace and have its events and incident removed in one statement (R13.9). `parent_event_id` has no foreign key, so a parent arriving in a later batch is accepted and resolved only during recompute (R13.5, R15.1). The extra `UNIQUE (traces.id)` makes the cross-project trace conflict a database invariant in addition to the app-level 409 check (R16.2); without it the composite PK alone would permit the same UUID in two projects.

Alembic: this DDL is the reference for `services/api/alembic/versions/0001_initial_capture_ingestion.py`; later changes are new migrations, never edits (R13.10).

### Retention (R13.9)

```python
# services/api/retention.py
async def purge_expired(session, now) -> int:
    cutoff = now - timedelta(days=7)
    result = await session.execute(
        text("DELETE FROM traces WHERE last_received_at < :cutoff"), {"cutoff": cutoff})
    await session.commit()
    return result.rowcount            # events + incidents cascade
```

An hourly `asyncio` task started in the API lifespan calls `purge_expired(session, clock.now())`. The function takes an injectable `now` so tests control time (R13.9, testing.md deterministic-clock rule).

---

## Sequence Diagrams

### Handled-500 path: buggy checkout → events stored → incident (http_5xx)

```mermaid
sequenceDiagram
    participant Client
    participant App as Buggy app + Middleware
    participant Hooks as capture_state
    participant Q as EventQueue
    participant Sender as BatchSender
    participant API as POST /events/batch
    participant DB as PostgreSQL

    Client->>App: POST /checkout {user_id, amount}
    App->>App: middleware sets trace_id, enqueue request_start (seq=1)
    App->>App: checkout(): debit committed, order INSERT raises (caught)
    App->>Hooks: capture_state("checkout", pre={bal:500000}, post={bal:350000})
    Hooks->>Q: enqueue state_snapshot (seq=2)
    App->>Q: middleware enqueue request_end (seq=3, status_code=500)
    App-->>Client: HTTP 500 (handler-returned, unchanged)

    Note over Sender: background flush
    Sender->>API: POST {events:[...]} (Bearer key)
    API->>API: size≤1MiB, auth, rate-limit, validate(extra=forbid), redact
    API->>DB: trace conflict check (none) → upsert trace
    API->>DB: INSERT events ON CONFLICT DO NOTHING
    API->>API: recompute completeness/anomalies
    API->>API: earliest trigger = request_end status 500 → http_5xx
    API->>DB: INSERT incidents ON CONFLICT (project_id,trace_id) DO UPDATE last_seen_at
    API-->>Sender: 202 {accepted:3, duplicates:0}
```

### Duplicate event path

```mermaid
sequenceDiagram
    participant Sender as BatchSender
    participant API as POST /events/batch
    participant DB as PostgreSQL

    Sender->>API: POST [event_id=abc]
    API->>DB: INSERT ... ON CONFLICT (project_id,event_id) DO NOTHING RETURNING
    DB-->>API: 1 row returned
    API-->>Sender: 202 {accepted:1, duplicates:0}
    Sender->>API: retry POST [event_id=abc]
    API->>DB: INSERT ... ON CONFLICT DO NOTHING RETURNING
    DB-->>API: 0 rows returned
    API-->>Sender: 202 {accepted:0, duplicates:1}
```

### SDK failure path: sender times out → checkout response unaffected

```mermaid
sequenceDiagram
    participant Client
    participant App as App + Middleware
    participant Q as EventQueue
    participant Sender as BatchSender
    participant API as Collector

    Client->>App: POST /checkout
    App->>Q: enqueue events (middleware + hooks, each via _safe)
    App-->>Client: HTTP 200 (original response, unchanged)
    Sender->>API: POST /events/batch
    API--xSender: TimeoutException
    Sender->>Sender: one retry, then count_drop(n). Never touches app thread.
```

---

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system — a formal statement about what the system should do, serving as the bridge between human-readable specifications and machine-verifiable guarantees.* Property numbering is 1:1 with `requirements.md` CP-1…CP-11.

### Property 1: CP-1 Redaction Completeness (prop_redaction_complete)

*For any* nested dict/list payload, after `redact()` runs in the SDK and in the API, no Forbidden_Key remains at any depth.

**Validates: Requirements 9, 10, 17.**
**Enforced by:** `packages/blackbox-sdk/blackbox/redaction.py` → `redact()`, called before enqueue (SDK) and before persistence (API).

### Property 2: CP-2 Redaction Preserves Safe Keys (prop_redaction_preserves_safe)

*For any* payload, `redact()` neither removes nor changes any key that is not a Forbidden_Key, nor that key's value apart from Forbidden_Keys nested within it.

**Validates: Requirements 9, 10.**
**Enforced by:** `redact()` copies non-forbidden keys unchanged and recurses only into containers.

### Property 3: CP-3 Safe-Field Schema Enforcement (prop_safe_field_schema)

*For any* Safe_Field_Schema and payload, the enqueued event contains only declared fields of the declared type for a declared operation; every declared field absent or wrongly typed appears in `missing_fields`; an undeclared operation enqueues nothing and increments the Drop_Counter.

**Validates: Requirements 5, 7.**
**Enforced by:** `blackbox/schema.py` → `apply_schema()` (bool rejected for int/float), called in `_emit` before `redact()` and enqueue.

### Property 4: CP-4 Deduplication Idempotence (prop_no_duplicate_storage)

*For any* set of events submitted any number of times in any batching, exactly one row exists per `(project_id, event_id)` and equals the first accepted copy.

**Validates: Requirements 12.1, 12.2, 12.3, 12.4**
**Enforced by:** PK `(project_id, event_id)` plus `INSERT … ON CONFLICT DO NOTHING RETURNING`.

### Property 5: CP-5 Arrival-Order Independence (prop_timeline_order_independent)

*For any* permutation and batching of the same events of one trace, the timeline order, `completeness` and `anomalies` are identical (`out_of_order_count` excluded, as it measures arrival order).

**Validates: Requirements 13, 15.**
**Enforced by:** `integrity.recompute()` reading the full stored set each time, and the timeline index `(project_id, trace_id, sequence, received_at, event_id)`.

### Property 6: CP-6 Completeness Exactness (prop_completeness_exact)

A trace is `complete` iff it has `request_start` at sequence 1, a `request_end`, contiguous sequences `1..request_end.sequence`, no Duplicate_Sequence and no unresolved `parent_event_id`; otherwise `anomalies` lists exactly the violated conditions.

**Validates: Requirements 15.1, 15.2, 15.3**
**Enforced by:** `integrity.recompute()` compared against a reference model.

### Property 7: CP-7 Sequence Monotonicity (prop_sequence_monotonic)

*For any* mix of middleware events and hook calls within one request, including concurrent requests, the sequences of each `trace_id` are exactly `1..N`.

**Validates: Requirements 4, 6.**
**Enforced by:** `TraceContext._TraceState.next_sequence()` (`itertools.count(1)`) in a per-task/thread `ContextVar`.

### Property 8: CP-8 Project Isolation (prop_project_isolation)

*For any* interleaving of two projects' batches, no row of one project references or alters a row of the other; a shared `trace_id` yields HTTP 409 `trace_conflict` with nothing written.

**Validates: Requirements 11, 13, 16.**
**Enforced by:** composite FK `events(project_id, trace_id) → traces`, `UNIQUE (traces.id)`, the pre-write ownership `SELECT`, and project-scoped queries.

### Property 9: CP-9 SDK Non-Interference (invariant_sdk_does_not_alter_response)

*Under any* SDK failure (hook exception, queue overflow, sender error, middleware instrumentation error), status, headers and body equal the uninstrumented app, and an unhandled exception is re-raised as the same object.

**Validates: Requirements 4, 5, 8.**
**Enforced by:** `_safe()` around every middleware instrumentation call, `wrapped_send` forwarding messages verbatim, bare `raise`, hooks and queue swallowing/counting failures, BatchSender catching all errors on its own thread.

### Property 10: CP-10 Incident Trigger Correctness (prop_incident_trigger)

*For any* set of events for one trace, exactly one incident exists if the set contains at least one Incident_Trigger, and none otherwise, regardless of how many triggers or batches arrive.

**Validates: Requirements 1, 14.**
**Enforced by:** the three-trigger detector with `INSERT … ON CONFLICT (project_id, trace_id) DO UPDATE SET last_seen_at`, `trigger` fixed at the earliest-sequence trigger.

### Property 11: CP-11 Checkout Characterization and Regression (invariant_checkout_balance)

With `fail_order_insert` enabled, the Buggy_App leaves balance 350,000 / 0 orders, the Fixed_App leaves 500,000 / 0 orders, both return HTTP 500; the Regression_Test fails on the balance assertion for buggy and passes for fixed, on each of 5 repeats.

**Validates: Requirements 1, 2, 3, 18.**
**Enforced by:** buggy `service.checkout` committing the debit before the INSERT; fixed `service.checkout` wrapping both in one transaction with rollback.

---

## Error Handling

| Failure scenario | Component | Behavior |
|---|---|---|
| EventQueue full | `EventQueue.enqueue` | Drop event, `count_drop()`, return False. Never block. (R5.6, R8.2) |
| Hook outside request context | `hooks._emit` | Drop, `count_drop()`, return None. (R5.5) |
| Hook / middleware internal error | `_safe`, `_emit` | Swallow, `count_drop()`, continue; response unchanged. (R4.9, R5.7) |
| Payload depth > 16 (SDK) | `redact()` → `DepthExceeded` | SDK drops event, `count_drop()`. (R9.3) |
| Payload depth > 16 (API) | validator | 422, no events persisted. (R11.6) |
| Unhandled exception in app | middleware | Emit `exception` + `request_end` (status 500), bare re-raise. (R4.7) |
| BatchSender 5xx / connect / timeout | `_flush` | One retry, else `count_drop(n)`; log class + count only. (R8.4, R8.6) |
| BatchSender 4xx | `_flush` | Drop batch, `count_drop(n)`, no retry. (R8.5) |
| Body > 1 MiB | size guard | 413, process nothing. (R11.4) |
| Auth missing / wrong | auth dep | 401, process nothing. (R11.3) |
| Rate limit exceeded | limiter | 429 + Retry-After, prior events unaffected. (R11.5) |
| Schema failure / unknown field | Pydantic + handler | 422, `{event_index, field, reason}`, no `input`/`ctx`, persist nothing. (R11.7, R11.8) |
| Cross-project trace_id | ownership check | 409 `trace_conflict`, write nothing. (R16.2) |
| Duplicate `(project_id, event_id)` | insert | `ON CONFLICT DO NOTHING`, counted in `duplicates`. (R12) |
| Retention run | `purge_expired` | Cascade-delete expired traces. (R13.9) |

---

## Testing Strategy

Tests are written in the same task as the code they cover. Hypothesis runs `max_examples=200` in CI, 50 locally; each property test is tagged `# Feature: capture-and-ingestion, Property N: <text>` and references its CP.

### Correctness properties → tests

| CP | Type | Test name | Location |
|---|---|---|---|
| CP-1 | Property | `prop_redaction_complete` | `tests/property/test_redaction.py` |
| CP-2 | Property | `prop_redaction_preserves_safe` | `tests/property/test_redaction.py` |
| CP-3 | Property | `prop_safe_field_schema` | `tests/property/test_sdk_schema.py` |
| CP-4 | Property | `prop_no_duplicate_storage` | `tests/property/test_ingestion.py` |
| CP-5 | Property | `prop_timeline_order_independent` | `tests/property/test_timeline.py` |
| CP-6 | Property | `prop_completeness_exact` | `tests/property/test_integrity.py` |
| CP-7 | Property | `prop_sequence_monotonic` | `tests/property/test_sdk_sequence.py` |
| CP-8 | Property + example | `prop_project_isolation`, `test_cross_project_fk_rejected` | `tests/property/test_isolation.py`, `tests/integration/test_isolation.py` |
| CP-9 | Example | `test_sdk_noninterference_{hook,queue,sender,middleware}` | `tests/integration/test_sdk_noninterference.py` |
| CP-10 | Property + example | `prop_incident_trigger`, `test_incident_{http5xx,exception,invariant,http200}` | `tests/property/test_incident.py`, `tests/unit/test_incident.py` |
| CP-11 | Example (5 repeats) | `test_buggy_characterization`, `test_fixed_characterization`, `test_failed_checkout_keeps_balance` | `tests/unit/test_checkout_demo.py` |

### Characterization vs regression (testing.md — do not merge)

- `test_buggy_characterization`: buggy → 500, balance 350,000, 0 orders (passes).
- `test_fixed_characterization`: fixed → 500, balance 500,000, 0 orders (passes).
- `test_failed_checkout_keeps_balance`: one identical regression test (500, 500,000, 0 orders) — **fails on buggy** with an `AssertionError` on the balance assertion, **passes on fixed**. 5 deterministic repeats per variant (R18.6).

### Targeted example / integration tests

| Test | Verifies | Location |
|---|---|---|
| `test_route_template_recorded` | `scope["route"].path` recorded, not resolved path; `<unmatched>` for no route | `tests/integration/test_middleware.py` |
| `test_seeded_secret_leakage_sdk` | `SEEDED-SECRET-<n>` in payloads, nested keys, exception, headers, query never leaves SDK | `tests/security/test_leakage.py` |
| `test_seeded_secret_leakage_api` | planted secrets never in stored rows, responses, logs; 4xx body carries none | `tests/security/test_leakage.py` |
| `test_auth_401` / `test_size_413` / `test_schema_422` / `test_rate_limit_429` | collector limits and auth | `tests/integration/test_collector.py` |
| `test_dedup_duplicate_event` | re-posted `event_id` → no second row, counted | `tests/unit/test_collector.py` |
| `test_sequence_gap` / `test_duplicate_sequence` / `test_out_of_order` / `test_late_parent` | anomalies and `out_of_order_count` | `tests/integration/test_integrity.py` |
| `test_retention_purge` | `purge_expired(session, now)` deletes >7d traces + cascade | `tests/integration/test_retention.py` |
| `test_bootstrap_upsert` / `test_bootstrap_bad_prefix` | one row per key; refuse to start without `bbk_` | `tests/integration/test_bootstrap.py` |

Unit tests stay focused on examples and edge cases; property tests carry broad input coverage.

---

## Out of scope / later specs

- **Replay (replay-and-verification spec).** A network-connected `replay-orchestrator` (DB creds, no Docker socket) writes a data-only job spec to an inbox volume; a `replay-sandbox` (`network_mode: none`, no creds, read-only, tmpfs) re-renders the test from its bundled template, checks hashes, and runs it. Details, outcome classification and the VERIFIED gate are deferred to that spec.
- **Dashboard (incident-explorer spec).** The Next.js timeline and state inspector read this data by polling; no UI is built here.
- AI analysis, the test generator, and all P1/P2 capabilities are out of scope.

## Deployment for this spec

`docker-compose.yml` defines only `db`, `api` and `checkout-demo`:

- `db`: `postgres:16-alpine`, internal network only, named volume.
- `api`: ports 8000; on start runs `alembic upgrade head` then the bootstrap upsert from `BLACKBOX_BOOTSTRAP_PROJECT_*`.
- `checkout-demo`: port 8001, `CHECKOUT_VARIANT=buggy|fixed`, `SDK_ALLOW_INSECURE_HTTP=true` and collector URL `http://api:8000` — the only place insecure HTTP is permitted.

`.env.example` lists every variable; `.env` is gitignored. No service mounts the Docker socket.
