# Design Document: incident-explorer

## Overview

incident-explorer adds a read path to BlackBox and a dashboard on top of it. It
adds no new infrastructure: no new service besides the `dashboard` container,
no broker, no cache, no new database.

| Part | Where | Reuses |
|---|---|---|
| Read key (migration `0002_read_keys`, bootstrap, CLI) | `services/api/alembic/versions/`, `api/bootstrap.py`, `api/keys.py`, `api/config.py` | `hash_key`, the bootstrap upsert, `SecretStr` settings |
| Reader auth `require_reader` | `api/auth.py` | the `require_project` lookup, one shared helper |
| Read API (7 `GET` endpoints) | new `api/reads.py` router | `tables.py`, `timeline.get_timeline`, `errors.ApiError`, `reduce_validation_errors`, `Clock` |
| Interactive demo (`/demo/trigger`, `/demo/reset`) | new `examples/checkout-demo/demo.py`; small edits to `app.py`, `failure.py`, `db.py`, `config.py` | existing `create_app`, `BlackBoxMiddleware`, `capture_state`, `blackbox.flush`, `blackbox.context.get_trace_id` |
| Dashboard + BFF | new `apps/dashboard/` (Next.js App Router, TS strict, Tailwind) | — |
| Compose | `docker-compose.yml`, `.env.example` | existing networks |

Design decisions that shape everything below:

1. **Two keys, two columns.** The ingestion key stays in `projects.key_hash`; the read key lives in `projects.read_key_hash`. Each dependency looks up only its own column, so an ingestion key never authorizes reads and a read key never authorizes the Collector (Req 1.5–1.7). The Collector code does not change.
2. **Diff and rewind logic live only in TypeScript, over one events response.** Field_Diff and State_At_Step are needed per Step inside the browser while the user scrubs. The dashboard derives Snapshots by filtering the `state_snapshot` rows of the same `/events` response that fills the timeline (normalizing `pre`/`post` like Req 8.2), so timeline and state cannot disagree when events arrive between two calls (Req 12.11). `/traces/{id}/state` stays for API consumers and is tested, but the dashboard does not call it.
3. **Keyset pagination with an opaque, validated cursor.** No offsets, no signed tokens (see Cursor format).
4. **The demo never touches the SDK and never alters `/checkout` responses.** The demo control routes are mounted outside the instrumented app; the trigger calls the instrumented app in-process through `httpx.ASGITransport`; context variables carry the failure override, the variant and a trace-id capture slot.
5. **Keys stay on the dashboard server.** Server components call the API through `lib/api.ts` (`import "server-only"`); the browser talks only to three BFF route handlers.
6. **Public by default, demo data only.** The dashboard has no user auth. `DASHBOARD_MODE=public-demo` (default) serves only a project with `projects.is_demo = true`, checked through `GET /api/v1/overview` → `project.is_demo`; any other project yields a fixed 503. `DASHBOARD_MODE=private` serves any project and must sit behind external access control (reverse-proxy auth or Coolify basic auth). Key prefixes (`bbk_`, `bbr_`) are enforced at every entry point so a swapped key fails at startup or first request rather than silently.
7. **Builds carry no secrets.** Environment variables are read only inside request handlers (`serverEnv()`), every page and route exports `dynamic = "force-dynamic"`, and fonts come from npm packages, so `next build` runs offline with no `DASHBOARD_*` variables (Req 9.11, 20.8).
8. **The `fixed` demo variant is not verification.** It only shows the corrected code path keeping the balance. Regression-test VERIFIED proof belongs to replay-and-verification; the UI uses no "verified"/"fixed" verdict language (Req 19.12).

## Architecture

```mermaid
flowchart LR
  subgraph Browser
    UI[HTML + client components]
  end
  subgraph dashboard["dashboard (Next.js server, :3000, internal+public)"]
    RSC[Server components<br/>lib/api.ts server-only<br/>holds DASHBOARD_API_READ_KEY]
    BFF[Route handlers<br/>/api/demo/trigger<br/>/api/demo/reset<br/>/api/traces/:id]
  end
  subgraph api["api (FastAPI, :8000)"]
    READS[api/reads.py<br/>require_reader]
    COLL[POST /api/v1/events/batch<br/>require_project]
  end
  PG[(PostgreSQL 16<br/>projects, traces,<br/>events, incidents)]
  subgraph demo["checkout-demo (:8001, internal only)"]
    OUTER[Starlette outer app]
    DEMO[Mount /demo<br/>demo.py, not instrumented]
    INST[Mount /<br/>create_app + BlackBoxMiddleware]
    SQLITE[(demo SQLite)]
  end

  UI -- "page requests" --> RSC
  UI -- "fetch JSON (no key)" --> BFF
  RSC -- "GET /api/v1/* Bearer bbr_" --> READS
  BFF -- "GET /api/v1/traces/:id Bearer bbr_" --> READS
  BFF -- "POST /demo/trigger, /demo/reset" --> OUTER
  OUTER --> DEMO
  OUTER --> INST
  DEMO -- "ASGITransport POST /checkout (in-process)" --> INST
  INST --> SQLITE
  DEMO --> SQLITE
  INST -- "SDK sender POST batch Bearer bbk_" --> COLL
  READS --> PG
  COLL --> PG
```

Demo trigger sequence (failure/buggy):

```mermaid
sequenceDiagram
  participant B as Browser
  participant F as BFF /api/demo/trigger
  participant D as demo.py /demo/trigger
  participant C as instrumented /checkout
  participant S as SDK queue+sender
  participant A as API Collector
  participant R as Read API
  B->>F: POST {scenario:"failure", variant:"buggy"}
  F->>F: rate limit, body allowlist
  F->>D: POST same body (5 s timeout)
  D->>D: lock (else 429 demo_busy), create Demo_User, prune to 200
  D->>D: set contextvars: failure override, variant, capture slot
  D->>C: httpx ASGITransport POST /checkout (same task)
  C->>S: request_start, state_snapshot, request_end
  C->>D: slot.trace_id = get_trace_id(); 500 {"ok": false}
  D->>D: reset contextvars
  D->>S: flush(timeout=3) in a worker thread
  S->>A: POST /api/v1/events/batch
  A->>A: integrity + incident (http_5xx)
  D-->>F: 200 {trace_id, http_status:500, 500000 → 350000, order_count:0}
  F-->>B: same JSON
  loop ≥ 500 ms apart, until Trace_Ready or the 10 s Poll_Deadline
    B->>F: GET /api/traces/{trace_id} (abort after remaining time)
    F->>R: GET /api/v1/traces/{trace_id}
    F-->>B: {id, status, completeness, anomalies, incident_id}
  end
  B->>B: Trace_Ready → navigate to /incidents/{incident_id}; else "still processing" with latest evidence
```

Network placement: `checkout-demo` is reachable only on the `internal` network, so the only way in from outside is the BFF, which adds the rate limit and body allowlist (Req 19.2–19.4, 20.2).

## Components and Interfaces

### API

#### `api/config.py` (Req 1.2, 1.3)

```python
bootstrap_read_key: SecretStr | None = None  # BLACKBOX_BOOTSTRAP_READ_KEY
bootstrap_project_is_demo: bool = False      # BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO (Req 1.12)
```

#### `api/keys.py` (Req 1.4)

```python
KEY_PREFIX = "bbk_"
READ_KEY_PREFIX = "bbr_"

def new_key(prefix: str = KEY_PREFIX) -> str:
    return prefix + secrets.token_urlsafe(32)  # 256 bits
```

`python -m api.keys new` is unchanged; `python -m api.keys new-read` prints one `bbr_` key. Nothing is stored.

#### `api/bootstrap.py` (Req 1.2, 1.3, 1.11)

`validate_bootstrap_key` gains three checks on `bootstrap_read_key`. Each failure logs and raises `BootstrapError` with the variable name only:

| Condition | Message |
|---|---|
| read key set, no `bbr_` prefix | `BLACKBOX_BOOTSTRAP_READ_KEY must start with 'bbr_'` |
| read key set, project key unset | `BLACKBOX_BOOTSTRAP_READ_KEY requires BLACKBOX_BOOTSTRAP_PROJECT_KEY` |
| read key equals project key | `BLACKBOX_BOOTSTRAP_READ_KEY must differ from BLACKBOX_BOOTSTRAP_PROJECT_KEY` |

The upsert writes both hashes:

```sql
INSERT INTO projects (id, name, key_hash, read_key_hash, is_demo)
VALUES (gen_random_uuid(), :name, :key_hash, :read_key_hash, :is_demo)
ON CONFLICT (key_hash) DO UPDATE
  SET name = EXCLUDED.name, read_key_hash = EXCLUDED.read_key_hash,
      is_demo = EXCLUDED.is_demo
```

`is_demo` follows `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO` on every start, like the read key (Req 1.12). The existing `bbk_` prefix check on `BLACKBOX_BOOTSTRAP_PROJECT_KEY` is unchanged (Req 1.13).

The environment is the source of truth: changing the read key rotates it, and unsetting it stores `NULL`, which disables reads. Repeated starts with the same values leave one row with the same hashes (Req 1.2). A unique conflict on `read_key_hash` (another project holds it) falls into the existing `IntegrityError` branch; its message becomes "bootstrap project conflicts with an existing project" so it no longer claims the cause is the name.

#### `api/auth.py` (Req 1.5, 1.6, 1.7)

One private helper, two public dependencies:

```python
async def _project_for(request: Request, column: Column[str]) -> UUID:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    key_hash = hash_key(token)
    async with request.app.state.sessionmaker() as session:
        row = (await session.execute(
            select(projects.c.id, column.label("h")).where(column == key_hash)
        )).first()
    if row is None or not hmac.compare_digest(row.h, key_hash):
        raise _unauthorized()
    return row.id

async def require_project(request: Request) -> UUID:   # Collector, unchanged behavior
    return await _project_for(request, projects.c.key_hash)

async def require_reader(request: Request) -> UUID:    # Read_API
    return await _project_for(request, projects.c.read_key_hash)
```

`NULL` never equals a hash, so projects without a read key cannot be read. Neither the token nor the hash is logged.

#### `api/errors.py` (Req 2.2)

`reduce_validation_errors` also strips a leading `"query"` or `"path"` element from `loc`, so a bad query parameter reports `field: "limit"` and a bad path id reports `field: "trace_id"`. The existing `"body"` handling is unchanged, so `tests/unit/test_errors.py` keeps passing.

Field segments are redacted with the shared rule (Req 2.8):

```python
from blackbox.redaction import is_forbidden
field = ".".join("<redacted>" if is_forbidden(p) else str(p) for p in loc) or None
```

An extra field `api_key` (an `extra_forbidden` error whose `loc` is the attacker-chosen key name) reports `field: "<redacted>"`. `project_id` and `user_email` are not Forbidden_Keys (`project_id` ends in `_id`, not `_key`), so `tests/unit/test_collector_schema.py` keeps passing unchanged. Integer segments (list indexes) are never forbidden.

#### `api/timeline.py` (Req 7.4, CP-5)

`get_timeline(session, project_id, trace_id, limit: int | None = None)`. With `limit`, it appends `.limit(limit)`. Existing callers pass nothing and get identical results. The events and state endpoints call `get_timeline(..., limit=1001)` so Timeline_Order has exactly one implementation.

#### `api/reads.py` (Req 2–8)

```python
router = APIRouter()  # main.py: api_v1.include_router(reads_router)

@router.get("/overview")                          -> Overview
@router.get("/incidents")                         -> Page[IncidentItem]
@router.get("/incidents/{id}")                    -> IncidentDetail
@router.get("/traces")                            -> Page[TraceSummary]
@router.get("/traces/{trace_id}")                 -> TraceSummary
@router.get("/traces/{trace_id}/events")          -> EventsResponse
@router.get("/traces/{trace_id}/state")           -> StateResponse
```

Every handler takes `project_id: Annotated[UUID, Depends(require_reader)]` and a query model `Annotated[XQuery, Query()]` with `extra="forbid"` (FastAPI ≥ 0.115; installed 0.165, so `services/api/pyproject.toml` raises its floor to `fastapi>=0.115`). Unknown parameters fail with reason `extra_forbidden` (Req 2.2). Path ids are typed `UUID`, so malformed ids return 422 before any query (Req 5.2, 7.5). Only `GET` routes exist, so other methods return 405 through the existing `StarletteHTTPException` handler (Req 2.1). No CORS middleware is added (Req 1.10).

Internal helpers (module-private):

| Helper | Purpose |
|---|---|
| `encode_cursor(ts, id) -> str`, `decode_cursor(s) -> tuple[datetime, UUID]` | Cursor format below |
| `_end_payload` | the `LEFT JOIN LATERAL` subquery selecting the Request_End `safe_payload` |
| `_summary_select(project_id)` | trace summary columns, reused by trace list, trace detail and incident detail |
| `_request_end_fields(payload) -> (method, route, status_code, duration_ms)` | type-checks client-supplied JSON: `str` or `None` for method/route; `status_code` via the existing `ingestion._status_code` rule (int 100–599); `duration_ms` int ≥ 0 |
| `_snapshot_side(payload, key) -> dict` | returns `payload[key]` if it is a dict, else `{}` (Req 8.2) |
| `_like_escape(q) -> str` | escapes `\`, `%`, `_` with `\` |
| `_not_found()` | `ApiError(404, "not_found", "Resource not found")`, identical for unknown and foreign ids (Req 1.9) |

##### Incident list SQL (Req 4)

Written with SQLAlchemy Core; the equivalent SQL is:

```sql
SELECT i.id, i.trace_id, i.status, i.trigger, i.invariant_id,
       i.opened_at, i.last_seen_at, t.completeness, re.safe_payload AS end_payload
FROM incidents i
JOIN traces t
  ON t.project_id = i.project_id AND t.id = i.trace_id
LEFT JOIN LATERAL (
  SELECT e.safe_payload FROM events e
  WHERE e.project_id = t.project_id AND e.trace_id = t.id
    AND e.type = 'request_end'
  ORDER BY e.sequence DESC, e.event_id DESC      -- Request_End (glossary)
  LIMIT 1
) re ON true
WHERE i.project_id = :project_id                              -- Req 1.8
  AND (:trigger      IS NULL OR i.trigger = :trigger)         -- 4.3
  AND (:completeness IS NULL OR t.completeness = :completeness) -- 4.4
  AND (:since        IS NULL OR i.opened_at >= :since)        -- 4.5, inclusive
  AND (:until        IS NULL OR i.opened_at <  :until)        -- 4.5, exclusive
  AND (:q IS NULL OR                                          -- 4.6
       i.trace_id::text ILIKE :q_prefix ESCAPE '\'
    OR (re.safe_payload ->> 'route') ILIKE :q_contains ESCAPE '\'
    OR EXISTS (SELECT 1 FROM events e2
               WHERE e2.project_id = i.project_id AND e2.trace_id = i.trace_id
                 AND e2.operation ILIKE :q_contains ESCAPE '\'))
  AND (:c_ts IS NULL OR (i.opened_at, i.id) < (:c_ts, :c_id))  -- keyset
ORDER BY i.opened_at DESC, i.id DESC
LIMIT :limit + 1
```

In Core the optional predicates are appended only when the parameter is present, rather than using `IS NULL OR`. `q_prefix = _like_escape(q) + "%"` and `q_contains = "%" + _like_escape(q) + "%"`. The extra row decides `next_cursor` (Req 2.4). `uuid::text` is lowercase and ILIKE is case-insensitive, so the trace-id prefix match is case-insensitive too.

Migration `0002` adds `idx_incidents_list (project_id, opened_at DESC, id DESC)` and `idx_traces_list (project_id, last_received_at DESC, id DESC)` so both list orders are index scans (Req 15.8).

##### Trace list and summary (Req 6, 7.2)

```sql
SELECT t.id, t.started_at, t.ended_at, t.last_received_at, t.status,
       t.completeness, t.anomalies, t.out_of_order_count,
       (SELECT count(*) FROM events e
         WHERE e.project_id = t.project_id AND e.trace_id = t.id) AS event_count,
       i.id AS incident_id, re.safe_payload AS end_payload
FROM traces t
LEFT JOIN incidents i ON i.project_id = t.project_id AND i.trace_id = t.id
LEFT JOIN LATERAL (...same Request_End subquery...) re ON true
WHERE t.project_id = :project_id
  [AND t.completeness = :completeness]
  [AND t.status BETWEEN :lo AND :hi]    -- status_class 2xx/3xx/4xx/5xx
  [AND t.status IS NULL]                -- status_class=none
  [AND i.id IS NOT NULL | AND i.id IS NULL]   -- has_incident
  [AND (t.last_received_at, t.id) < (:c_ts, :c_id)]
ORDER BY t.last_received_at DESC, t.id DESC
LIMIT :limit + 1
```

Trace detail is the same select with `t.id = :trace_id` and no limit. Incident detail is the incident row joined to this select.

##### Overview (Req 3)

Three aggregate queries plus `SELECT name, is_demo FROM projects WHERE id = :p` (the `project` object, Req 3.4), each filtered by `project_id`, with `now = request.app.state.clock.now()` and `day_ago = now - 24h`. "Last 24 h" means `day_ago <= ts <= now`.

```sql
SELECT count(*) AS traces_total,
       count(*) FILTER (WHERE last_received_at BETWEEN :day_ago AND :now) AS traces_24h,
       count(*) FILTER (WHERE completeness = 'incomplete') AS incomplete_traces
FROM traces WHERE project_id = :p;

SELECT count(*) AS incidents_total,
       count(*) FILTER (WHERE opened_at BETWEEN :day_ago AND :now) AS incidents_24h,
       count(*) FILTER (WHERE trigger = 'exception')           AS exception,
       count(*) FILTER (WHERE trigger = 'http_5xx')            AS http_5xx,
       count(*) FILTER (WHERE trigger = 'invariant_violation') AS invariant_violation
FROM incidents WHERE project_id = :p;

SELECT count(*) AS events_total,
       count(*) FILTER (WHERE received_at BETWEEN :day_ago AND :now) AS events_24h,
       max(received_at) AS latest_event_at
FROM events WHERE project_id = :p;
```

No SDK-side values are returned (Req 3.3).

##### Events and state (Req 7.3, 7.4, 8)

```python
rows = await get_timeline(session, project_id, trace_id, limit=1001)
truncated, rows = len(rows) > 1000, rows[:1000]
# events: every row; state: rows with type == "state_snapshot",
# pre/post = _snapshot_side(row.safe_payload, "pre"/"post")
```

Both endpoints first check that the trace exists for `project_id`; otherwise they return 404 (Req 7.5, 8.3).

#### Cursor format (Req 2.4, 2.5, 2.2)

- Encoding: `base64url(json.dumps([sort_ts.isoformat(), str(row_id)], separators=(",", ":")))` with `=` padding stripped. `sort_ts` is `opened_at` for incidents and `last_received_at` for traces. Example: `WyIyMDI2LTAxLTAxVDEyOjAwOjAwKzAwOjAwIiwiN2Y...`.
- Decoding accepts at most 256 characters, restores padding, base64url-decodes with `validate=True`, parses JSON, and requires a 2-element list of `[aware ISO datetime, UUID]`. Any failure returns 422 with `{"event_index": null, "field": "cursor", "reason": "invalid_cursor"}`.
- Cursors are not signed. A hand-edited but well-formed cursor only moves the start position inside the caller's own project, because every query is still filtered by `project_id`. Signing would add a secret and protect nothing.
- A cursor encodes only the sort key, so clients repeat the same filters with it (Req 2.5).

### Checkout demo

#### `failure.py` (Req 17)

Tri-state override: `True` forces failure, `False` forces success even with the global toggle on, `None` follows the toggle.

```python
from contextvars import ContextVar

request_override: ContextVar[bool | None] = ContextVar("fail_order_insert_override", default=None)

class FailureToggle:
    ...  # enable() / disable() unchanged (Req 17.4)
    def is_enabled(self) -> bool:
        override = request_override.get()
        return self._flag.is_set() if override is None else override  # 17.1, 17.2, 17.5
```

#### `app.py` (Req 16.4, 16.6)

```python
variant_override: ContextVar[str | None] = ContextVar("demo_variant", default=None)
capture_slot: ContextVar[dict[str, UUID | None] | None] = ContextVar("demo_capture", default=None)

def create_app(variant: str) -> FastAPI:
    checkouts = {v: _load_checkout(v) for v in ("buggy", "fixed")}  # both loaded (16.6)
    if variant not in checkouts:
        raise ValueError("CHECKOUT_VARIANT must be 'buggy' or 'fixed'")
    ...
    @app.post("/checkout")
    def checkout_route(body: CheckoutBody) -> JSONResponse:
        checkout = checkouts[variant_override.get() or variant]
        ...  # unchanged body
        slot = capture_slot.get()
        if slot is not None:  # only demo-triggered calls; response is unchanged
            slot["trace_id"] = blackbox.context.get_trace_id()
        return JSONResponse({"ok": ok}, status_code=200 if ok else 500)
```

`checkout_route` is a sync handler, so Starlette runs it in a worker thread with a copy of the request context. The copy includes the three context variables and the SDK trace. The slot is a shared mutable dict, so the write is visible to the trigger after the call returns.

`create_app_from_env()` returns `create_app(variant)` unchanged when `CHECKOUT_DEMO_ENABLED` is false, so `/demo/*` returns 404 (Req 16.1). When it is true, it returns the outer app:

```python
def compose(checkout_app: FastAPI) -> Starlette:
    return Starlette(
        routes=[Mount("/demo", create_demo_app(checkout_app)), Mount("/", checkout_app)],
        # Starlette does not run lifespans of mounted apps; reuse the seed-user lifespan.
        lifespan=lambda _: checkout_app.router.lifespan_context(checkout_app),
    )
```

`/demo` comes first because Starlette matches routes in order. The outer app has no `BlackBoxMiddleware`, so demo control requests create no trace.

#### `config.py`

`demo_enabled: bool = False` (`CHECKOUT_DEMO_ENABLED`, through the existing `CHECKOUT_` prefix).

`create_app_from_env()` refuses to start when `demo_enabled` is true and `sdk_project_key` is unset or does not start with `bbk_`: it logs `"SDK_PROJECT_KEY must start with 'bbk_' when CHECKOUT_DEMO_ENABLED=true"` and raises `RuntimeError` with the same text, never the value (Req 16.13). With the demo disabled, the existing behavior (SDK initialised only when both URL and key are set) is unchanged.

#### `db.py` (Req 16.3, 16.12, 18)

The schema gains `CREATE TABLE IF NOT EXISTS demo_users (id TEXT PRIMARY KEY REFERENCES users(id), created_at TEXT NOT NULL)`.

```python
MAX_DEMO_USERS = 200

def create_demo_user(balance: int = 500_000) -> str:
    """Insert a new Demo_User and prune the oldest beyond MAX_DEMO_USERS, in one commit."""

def delete_demo_user(user_id: str) -> bool:
    """Delete one Demo_User and its orders; False if user_id is not a Demo_User."""
```

Pruning selects `SELECT id FROM demo_users ORDER BY rowid DESC LIMIT -1 OFFSET 200`, then deletes those ids from `orders`, `demo_users` and `users`. `rowid` is insertion order, which keeps pruning deterministic. The seeded user is never inserted into `demo_users`, so neither pruning nor reset can reach it. `delete_demo_user` also returns `False` for `SEED_USER_ID` explicitly.

#### `demo.py` (Req 16, 18)

```python
class TriggerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["success", "failure"]
    variant: Literal["buggy", "fixed"]

class ResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_user_id: UUID

class TriggerResult(BaseModel):
    trace_id: UUID | None
    http_status: int
    balance_before: int
    balance_after: int
    order_count: int
    session_user_id: UUID

def create_demo_app(checkout_app: ASGIApp) -> FastAPI: ...
```

Trigger steps:

```python
lock = asyncio.Lock()
client = httpx.AsyncClient(transport=httpx.ASGITransport(app=checkout_app),
                           base_url="http://checkout-demo")

@app.post("/trigger")
async def trigger(body: TriggerBody) -> TriggerResult:
    if lock.locked():                       # no await between check and acquire
        raise DemoError(429, "demo_busy")   # 16.11, no Demo_User created
    async with lock:
        user_id = db.create_demo_user()     # 16.3, 16.12
        before = db.read_balance(user_id)
        slot: dict[str, UUID | None] = {"trace_id": None}
        tokens = (
            failure.request_override.set(body.scenario == "failure"),  # 16.5
            variant_override.set(body.variant),
            capture_slot.set(slot),
        )
        try:
            r = await client.post("/checkout", json={"user_id": user_id, "amount": 150_000})
        finally:                            # 17.3: cleared even when the call raises
            capture_slot.reset(tokens[2]); variant_override.reset(tokens[1])
            failure.request_override.reset(tokens[0])
        await asyncio.to_thread(blackbox.flush, 3.0)   # 16.7, keeps the loop free
        return TriggerResult(trace_id=slot["trace_id"], http_status=r.status_code,
                             balance_before=before, balance_after=db.read_balance(user_id),
                             order_count=db.count_orders(user_id), session_user_id=user_id)
```

- The success scenario sets the override to `False`, not `None`, so an enabled global toggle cannot turn a requested success into a failure (Req 16.10).
- `httpx.ASGITransport` awaits the ASGI app inside the calling task, so context variables set by the trigger are visible to the middleware and, through Starlette's copied context, to the sync handler. A dedicated test proves this (Testing Strategy, `test_override_propagates_through_asgi_transport`).
- Flush uses 3 s, not 5 s, so the trigger fits inside the BFF's 5 s upstream timeout. Req 16.7 says at most 5 s.
- `trace_id` is `null` only when the SDK is not initialised, which happens in unit tests that build the app without `blackbox.init`. In Compose the SDK is always configured.
- `reset` takes the same lock with a blocking `async with`, so a reset cannot delete a Demo_User halfway through a trigger.
- `demo.py` installs one exception handler for `RequestValidationError` that returns the shared Error_Body shape with `{event_index: null, field, reason}`, the fixed message "Request validation failed" and no input values; field segments that are Forbidden_Keys become `"<redacted>"` via `blackbox.redaction.is_forbidden` (the SDK is already a dependency of the demo) (Req 23). The checkout-demo cannot import `api.errors` (separate package), so the handler is about ten lines. `DemoError` bodies use one fixed message per code (`demo_busy` "A demo checkout is already running", `not_found` "Resource not found"). `docs_url`, `redoc_url` and `openapi_url` are `None`.
- `reset` calls `db.delete_demo_user`, which deletes only an id present in `demo_users`; the seeded user is never in that table and is also refused explicitly (Req 18.1, 18.2).

### Dashboard

Described in Frontend Architecture below.

## Data Models

### Migration `0002_read_keys`

`services/api/alembic/versions/0002_read_keys.py`, `down_revision = "0001_initial_capture_ingestion"`. Migration `0001` is not edited (Req 1.1).

```python
def upgrade() -> None:
    op.add_column("projects", sa.Column("read_key_hash", sa.Text(), nullable=True))
    op.add_column("projects", sa.Column("is_demo", sa.Boolean(), nullable=False,
                                        server_default=sa.false()))
    op.create_unique_constraint("uq_projects_read_key_hash", "projects", ["read_key_hash"])
    op.create_check_constraint(
        "ck_projects_keys_differ", "projects", "read_key_hash IS DISTINCT FROM key_hash"
    )
    op.create_index("idx_incidents_list", "incidents",
                    ["project_id", sa.text("opened_at DESC"), sa.text("id DESC")])
    op.create_index("idx_traces_list", "traces",
                    ["project_id", sa.text("last_received_at DESC"), sa.text("id DESC")])

def downgrade() -> None:
    op.drop_index("idx_traces_list", "traces")
    op.drop_index("idx_incidents_list", "incidents")
    op.drop_constraint("ck_projects_keys_differ", "projects")
    op.drop_constraint("uq_projects_read_key_hash", "projects")
    op.drop_column("projects", "is_demo")
    op.drop_column("projects", "read_key_hash")
```

The unique constraint creates the index used for the read-key lookup (Req 1.5). The check constraint backs up the bootstrap check that a project's two keys differ. `tables.py` mirrors the new column, constraints and indexes.

### Response models (`api/schemas/reads.py`)

Pydantic v2. UUIDs serialize as lowercase strings; timezone-aware datetimes from `asyncpg` serialize as UTC ISO-8601 (`2026-01-01T12:00:00Z`) (Req 2.7).

```python
Trigger = Literal["exception", "http_5xx", "invariant_violation"]
Completeness = Literal["complete", "incomplete"]

T = TypeVar("T")

class Page(BaseModel, Generic[T]):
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
```

### Query models (`api/schemas/reads.py`)

All use `model_config = ConfigDict(extra="forbid")`.

```python
Limit = Annotated[int, Field(ge=1, le=100)]
Cursor = Annotated[str, StringConstraints(max_length=256)]
SearchText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]

class IncidentQuery(BaseModel):
    limit: Limit = 25
    cursor: Cursor | None = None
    trigger: Trigger | None = None
    completeness: Completeness | None = None
    since: AwareDatetime | None = None
    until: AwareDatetime | None = None
    q: SearchText | None = None
    # model_validator: since < until, else field "since", reason "since_not_before_until"

class TraceQuery(BaseModel):
    limit: Limit = 25
    cursor: Cursor | None = None
    completeness: Completeness | None = None
    status_class: Literal["2xx", "3xx", "4xx", "5xx", "none"] | None = None
    has_incident: bool | None = None   # accepts "true"/"false"

class NoQuery(BaseModel):  # overview, detail, events, state: any parameter is unknown
    pass
```

`AwareDatetime` rejects naive datetimes; values are converted to UTC before use (Req 2.6). The `since`/`until` check is raised as an `ApiError(422)` from the handler (not as a Pydantic error) so the detail is exactly `{field: "since", reason: "since_not_before_until"}`.

### Demo SQLite

| Table | Columns | Change |
|---|---|---|
| `users` | `id TEXT PK`, `balance INTEGER` | unchanged |
| `orders` | `id TEXT PK`, `user_id TEXT FK`, `amount INTEGER` | unchanged |
| `demo_users` | `id TEXT PK REFERENCES users(id)`, `created_at TEXT NOT NULL` (UTC ISO) | new |

## API Contracts

All Read_API calls need `Authorization: Bearer bbr_…`. All errors use the Error_Body. Status codes common to every Read_API endpoint:

| Status | When | `error.code` |
|---|---|---|
| 200 | success | — |
| 401 | no bearer, unknown token, Ingestion_Key (`WWW-Authenticate: Bearer`) | `unauthorized` |
| 404 | path id unknown or owned by another project (same body) | `not_found` |
| 405 | any non-GET method | `method_not_allowed` |
| 422 | unknown/malformed/out-of-range parameter, bad cursor, bad path UUID, `since >= until` | `validation_error` |

Example 422 (value never echoed):

```json
{"error": {"code": "validation_error", "message": "Request validation failed",
  "details": [{"event_index": null, "field": "limit", "reason": "less_than_equal"}]}}
```

### `GET /api/v1/overview`

```json
{
  "project": {"name": "blackbox-demo", "is_demo": true},
  "traces_total": 12, "incidents_total": 3, "events_total": 48,
  "traces_24h": 12, "incidents_24h": 3, "events_24h": 48,
  "incomplete_traces": 0,
  "incidents_by_trigger": {"exception": 0, "http_5xx": 3, "invariant_violation": 0},
  "latest_event_at": "2026-12-02T10:15:03.120000Z"
}
```

### `GET /api/v1/incidents?limit&cursor&trigger&completeness&since&until&q`

```json
{
  "items": [{
    "id": "5b0c…", "trace_id": "9e1f…", "status": "OPEN", "trigger": "http_5xx",
    "invariant_id": null,
    "opened_at": "2026-12-02T10:15:03.118000Z", "last_seen_at": "2026-12-02T10:15:03.118000Z",
    "method": "POST", "route": "/checkout", "status_code": 500, "completeness": "complete"
  }],
  "next_cursor": "WyIyMDI2LTEyLTAyVDEwOjE1OjAzLjExODAwMCswMDowMCIsIjViMGMuLi4iXQ"
}
```

### `GET /api/v1/incidents/{id}`

`IncidentItem` fields plus `"trace": TraceSummary` (below).

### `GET /api/v1/traces?limit&cursor&completeness&status_class&has_incident`

`{"items": [TraceSummary, ...], "next_cursor": string | null}`

### `GET /api/v1/traces/{trace_id}`

```json
{
  "id": "9e1f…", "started_at": "2026-12-02T10:15:02.990000Z",
  "ended_at": "2026-12-02T10:15:03.020000Z", "last_received_at": "2026-12-02T10:15:03.118000Z",
  "status": 500, "completeness": "complete", "anomalies": [], "out_of_order_count": 0,
  "event_count": 3, "incident_id": "5b0c…",
  "method": "POST", "route": "/checkout", "status_code": 500, "duration_ms": 31
}
```

### `GET /api/v1/traces/{trace_id}/events`

```json
{
  "items": [
    {"event_id": "…", "sequence": 1, "type": "request_start", "operation": "POST",
     "safe_payload": {}, "missing_fields": [], "parent_event_id": null,
     "recorded_at": "…Z", "received_at": "…Z"},
    {"event_id": "…", "sequence": 2, "type": "state_snapshot", "operation": "checkout",
     "safe_payload": {"pre": {"balance": 500000, "order_count": 0},
                      "post": {"balance": 350000, "order_count": 0}},
     "missing_fields": [], "parent_event_id": null, "recorded_at": "…Z", "received_at": "…Z"},
    {"event_id": "…", "sequence": 3, "type": "request_end", "operation": "POST /checkout",
     "safe_payload": {"method": "POST", "route": "/checkout", "status_code": 500, "duration_ms": 31},
     "missing_fields": [], "parent_event_id": null, "recorded_at": "…Z", "received_at": "…Z"}
  ],
  "truncated": false
}
```

### `GET /api/v1/traces/{trace_id}/state`

```json
{
  "items": [{"event_id": "…", "sequence": 2, "operation": "checkout",
             "pre": {"balance": 500000, "order_count": 0},
             "post": {"balance": 350000, "order_count": 0},
             "missing_fields": []}],
  "truncated": false
}
```

### Demo_Service (internal network only)

| Endpoint | Request | Responses |
|---|---|---|
| `POST /demo/trigger` | `{"scenario": "success"\|"failure", "variant": "buggy"\|"fixed"}` | 200 `TriggerResult`; 422 `validation_error`; 429 `demo_busy`; 404 when `CHECKOUT_DEMO_ENABLED` is not true |
| `POST /demo/reset` | `{"session_user_id": "<uuid>"}` | 204; 404 `not_found` (seeded, non-demo or unknown user; nothing deleted); 422; 404 when disabled |

`TriggerResult` for failure/buggy:

```json
{"trace_id": "9e1f…", "http_status": 500, "balance_before": 500000,
 "balance_after": 350000, "order_count": 0, "session_user_id": "c2d4…"}
```

Expected outcomes (Req 16.8–16.10): failure/buggy 500, 350000, 0; failure/fixed 500, 500000, 0; success/either 200, 350000, 1.

### BFF routes (same origin as the dashboard)

| Route | Request | Responses |
|---|---|---|
| `POST /api/demo/trigger` | `content-type: application/json`, body as Demo_Trigger | 200 `TriggerResult`; 413 `payload_too_large`; 415; 422; 429 + `Retry-After` (limiter or forwarded `demo_busy`); 502 `upstream_unavailable`; 503 `dashboard_misconfigured` |
| `POST /api/demo/reset` | `{"session_user_id": "<uuid>"}` | 204; 404; 413; 415; 422; 429 + `Retry-After`; 502; 503 |
| `GET /api/traces/{id}` | — | 200 `{id, status, completeness, anomalies, incident_id}`; 404; 422; 429 + `Retry-After` (120/min); 502; 503 |

BFF error bodies use the same Error_Body shape.

## Demo Mechanics

Summary of how each demo requirement is met without changing the SDK or the `/checkout` response:

| Concern | Mechanism | Req |
|---|---|---|
| Demo routes off by default | `create_app_from_env` returns the plain app unless `CHECKOUT_DEMO_ENABLED=true` | 16.1 |
| Demo control requests create no trace | outer Starlette app without middleware; `/demo` mounted beside the instrumented app | 16.4 |
| Exactly one trace per trigger | one in-process `POST /checkout` through `BlackBoxMiddleware` | 16.4 |
| Failure for one request only | `failure.request_override` context variable, reset in `finally` | 16.5, 17 |
| Both variants in one process | `checkouts` dict; `variant_override` context variable picks per request; default is `CHECKOUT_VARIANT` | 16.6 |
| trace id without SDK changes | `capture_slot` filled by the handler from `blackbox.context.get_trace_id()` | 16.7 |
| Events reach the Collector before the reply | `blackbox.flush(3.0)` in a worker thread | 16.7 |
| One trigger at a time | `asyncio.Lock`, `locked()` check → 429 | 16.11 |
| At most 200 Demo_Users | prune in `create_demo_user` | 16.12 |
| Seeded user untouchable | never in `demo_users`; explicit check in `delete_demo_user` | 18.2 |
| Platform telemetry untouched | the demo has no platform DB access; only retention deletes traces | 18.3 |

Public `/checkout` stays byte-for-byte the same: without the demo context variables, `variant_override.get()` is `None` (configured variant), `request_override.get()` is `None` (global toggle), and `capture_slot.get()` is `None` (no write).

## Frontend Architecture

Everything lives in `apps/dashboard/`.

Dependencies: `next`, `react`, `react-dom`, `lucide-react`, `server-only`, `@fontsource-variable/jetbrains-mono`, `@fontsource/ibm-plex-sans`. Dev: `typescript`, `tailwindcss`, `@tailwindcss/postcss`, `vitest`, `fast-check`, `@playwright/test`, `@types/node`, `@types/react`, `eslint`, `eslint-config-next`. No component library, state library, SWR or date library.

Next.js version: the current stable release, pinned exactly in `package-lock.json`. The design uses `params`/`searchParams` as Promises (the Next 15+ API) and `next.config.ts` with `output: "standalone"`. `structure.md` now says current stable Next.js.

Build without secrets (Req 9.11, 20.8): every `page.tsx` and `route.ts` exports `export const dynamic = "force-dynamic"`; no module reads `process.env` at top level; `serverEnv()` is called inside handlers. CI runs `npm run build` with no `DASHBOARD_*` variables set to prove it.

### Mode and key guard (Req 9.7–9.10)

`lib/guard.ts` (`import "server-only"`) exports `guard(): Promise<Result<void>>`, called first by every page and BFF route:

1. `serverEnv()` validates config: `DASHBOARD_MODE` ∈ {`public-demo` (default when unset), `private`}; `DASHBOARD_API_READ_KEY` starts with `bbr_`. A failure returns 503 `dashboard_misconfigured` with a fixed message naming the variable (for example "dashboard misconfigured: DASHBOARD_API_READ_KEY must start with 'bbr_'") and no API call.
2. `private`: return ok.
3. `public-demo`: if the module-level `verifiedDemo` flag is true, return ok. Otherwise call `api.overview()`; if `project.is_demo === true`, set `verifiedDemo = true` and return ok; if `false`, return the Misconfigured_Response ("dashboard misconfigured: public mode requires a demo project"); on upstream error return that error and leave the flag unset (re-verified next request).
4. Any later upstream 401 clears `verifiedDemo`, so a rotated key is re-verified.

Pages render the `ErrorState` for a 503 (title "Dashboard misconfigured", the fixed message, no telemetry). BFF routes return the Error_Body with status 503. `private` mode has no in-app authentication; README states it must be deployed behind reverse-proxy authentication or Coolify basic auth.

### Route map

| Path | File | Kind | Data | Req |
|---|---|---|---|---|
| `/` | `app/page.tsx` | server | `api.overview()`, `api.incidents({limit: 5})` | 10 |
| `/incidents` | `app/incidents/page.tsx` | server | `api.incidents(filters)` | 11 |
| `/incidents/[id]` | `app/incidents/[id]/page.tsx` | server + `TraceExplorer` client | `api.incident(id)` first, then `api.events(incident.trace_id)`; snapshots derived from the events | 12 |
| `/traces` | `app/traces/page.tsx` | server | `api.traces(filters)` | 13.1 |
| `/traces/[id]` | `app/traces/[id]/page.tsx` | server + `TraceExplorer` | `api.trace(id)` and `api.events(id)` in parallel (same id is known); snapshots derived from the events | 13.2, 13.3 |
| `/demo` | `app/demo/page.tsx` | server shell + `DemoPanel` client | none at render | 19.1 |
| `POST /api/demo/trigger` | `app/api/demo/trigger/route.ts` | BFF | Demo_Service | 19.2–19.4 |
| `POST /api/demo/reset` | `app/api/demo/reset/route.ts` | BFF | Demo_Service | 19.2–19.4 |
| `GET /api/traces/[id]` | `app/api/traces/[id]/route.ts` | BFF (poll target) | `api.trace(id)` | 19.5 |
| — | `app/**/loading.tsx` | Skeleton + text label | — | 14.1 |
| — | `app/not-found.tsx` | NotFound state | — | 14.3 |
| — | `app/error.tsx` | ErrorState with retry (`reset()`) | — | 14.4 |

### Modules

| Module | Exports | Notes |
|---|---|---|
| `lib/env.ts` | `serverEnv()` | `import "server-only"`; reads `DASHBOARD_MODE`, `DASHBOARD_API_URL`, `DASHBOARD_API_READ_KEY`, `DASHBOARD_DEMO_URL`, `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR`, `DASHBOARD_TRUST_PROXY` at request time only; validates mode and `bbr_` prefix; no `NEXT_PUBLIC_` names (Req 9.1, 9.10, 9.11) |
| `lib/guard.ts` | `guard()` | mode and demo-project check, cached per process (Req 9.7–9.10) |
| `lib/api.ts` | `api.{overview, incidents, incident, traces, trace, events, state}`, `demo.{trigger, reset}` | `import "server-only"`; the only module that calls the API or the Demo_Service (Req 9.2, 9.6); `api.state` exists for parity but no page calls it; 204 returns `{ok: true, data: undefined}` without parsing (Req 9.12) |
| `lib/body.ts` | `readCappedJson(req, maxBytes)` | rejects on `Content-Length > maxBytes` before reading, then reads `req.body` as a stream and aborts once the byte count exceeds `maxBytes` → 413 `payload_too_large` (Req 19.9) |
| `lib/types.ts` | response types mirroring the Pydantic models, `ErrorBody`, `Result<T>` | shared by server and client |
| `lib/bff.ts` | `triggerDemo`, `resetDemo`, `getTrace` | browser-side typed client for the three BFF routes; no keys |
| `lib/diff.ts` | `jsonEqual(a, b): boolean`, `fieldDiff(pre, post): FieldDiff[]` | pure (CP-7) |
| `lib/rewind.ts` | `snapshotsFromEvents(events)`, `clampStep(step, n)`, `stepForKey(step, n, key)`, `stateAtStep(snapshots, step)`, `parseStep(raw, n)` | pure (CP-8). `n = 0` → step `null`, controls disabled, `stateAtStep` none. `parseStep`: missing, non-integer or `NaN` → `n - 1`; integers clamped to `0..n-1` (Req 12.13, 12.14). `snapshotsFromEvents` keeps `state_snapshot` rows with their Step index and non-object `pre`/`post` as `{}` |
| `lib/query.ts` | `parseIncidentFilters(sp)`, `parseTraceFilters(sp)`, `toApiParams(f)`, `toHref(path, f)` | pure URL state; drops empty and unknown keys; converts `datetime-local` (labelled UTC) to `YYYY-MM-DDTHH:mm:00Z` |
| `lib/anomalies.ts` | `ANOMALY_TEXT`, `explainAnomaly(a)` | exact strings of Req 12.7; unknown codes return "unrecognized anomaly" plus the code as text |
| `lib/format.ts` | `formatRupiah`, `formatUtc`, `shortId`, `statusClass` | pure |
| `lib/poll.ts` | `isTraceReady(summary, scenario)`, `pollTrace(fetchTrace, {traceId, scenario, intervalMs, deadlineMs, sleep, now})` | pure with injected `sleep`/`now` (CP-12); see Polling below |
| `lib/ratelimit.ts` | `createLimiter({limit, windowMs, maxKeys})` → `check(key, now)`, `clientKey(headers, trustProxy)` | in-process sliding window, bounded key map (Req 19.3, 19.4, 19.10, 19.11) |

```ts
// lib/types.ts
export type Result<T> =
  | { ok: true; data: T }
  | { ok: false; status: number; error: { code: string; message: string; details: ErrorDetail[] } };

export type FieldChange = "unchanged" | "changed" | "added" | "removed";
export type FieldDiff = { field: string; pre?: unknown; post?: unknown; change: FieldChange };
```

```ts
// lib/api.ts (shape)
import "server-only";
async function get<T>(path: string, params?: URLSearchParams): Promise<Result<T>> {
  const { apiUrl, readKey } = serverEnv();
  try {
    const res = await fetch(`${apiUrl}/api/v1${path}${params ? `?${params}` : ""}`, {
      headers: { authorization: `Bearer ${readKey}` },
      cache: "no-store",
      signal: AbortSignal.timeout(5000),
    });
    const body: unknown = await res.json();
    if (res.ok) return { ok: true, data: body as T };
    return { ok: false, status: res.status, error: pickError(body) }; // code/message/details only (9.4)
  } catch {
    return { ok: false, status: 502, error: UPSTREAM_UNAVAILABLE };   // 9.5
  }
}
```

Pages receive a `Result` instead of catching thrown errors. In production, Next.js hides thrown server-component error messages from `error.tsx`, so returning the failure lets the page render the right state: 404 calls `notFound()`, 502 renders "API unreachable", anything else renders ErrorState with the code (Req 14.2–14.4).

### BFF route handlers (Req 9.4, 9.5, 19.2–19.4)

Common rules for both POST handlers, in order:

0. `guard()` (mode and key check); failure returns its Error_Body (503).
1. `content-type` must be `application/json`, otherwise 415 `unsupported_media_type`. This forces a CORS preflight for cross-site requests, and no CORS headers are ever sent, so another site cannot trigger demos from a visitor's browser.
2. Rate limit: `demoLimiter.check(clientKey(headers, trustProxy), Date.now())`. Over the limit returns 429 `rate_limited` with `Retry-After` in seconds, before any upstream call.
3. Body: `readCappedJson(req, 1024)`: `Content-Length` above 1 KiB → 413 `payload_too_large` before reading; otherwise the stream is read with a running byte count and cancelled once it passes 1 KiB → 413. Then JSON parse and exact allowlist: trigger needs exactly `{scenario, variant}` with the enum values; reset needs exactly `{session_user_id}` matching a UUID, and only that validated UUID is forwarded. Anything else returns 422 `validation_error` with field and reason, never the value; Forbidden_Key field names are reported as `"<redacted>"` (Req 23).
4. Upstream call through `lib/api.ts` `demo.*` with a 5 s timeout. Network error or timeout returns 502 `upstream_unavailable`. An upstream error forwards only `code`, `message`, `details` with the upstream status; no upstream headers. Reset's 204 is returned without body parsing.
5. Success: trigger returns the six allowlisted result fields; reset returns 204.

Every BFF error body uses one fixed message per code (`unsupported_media_type`, `payload_too_large`, `validation_error`, `rate_limited`, `upstream_unavailable`, `dashboard_misconfigured`) (Req 23.1).

`clientKey`: only with `DASHBOARD_TRUST_PROXY=true` is `X-Forwarded-For` read, and then only its rightmost entry. That is correct only behind exactly one proxy that appends the peer address to (or overwrites) the header, such as Coolify's Traefik; any earlier entries are client-controlled. Otherwise the header is ignored and the key is the constant `"shared"`, because route handlers in a self-hosted Next.js server do not expose the peer address.

Limiter (`createLimiter`): `Map<string, number[]>` of request timestamps. `check(key, now)` drops that key's timestamps older than `windowMs`, deletes the entry if empty, and admits when fewer than `limit` remain. When the map holds `maxKeys` (10,000) entries and `key` is new, it sweeps every entry's expired timestamps; if the map is still full, the request is counted under the `"overflow"` key. `Retry-After` is `ceil((oldest + windowMs - now) / 1000)`. Two instances: `demoLimiter` (`DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR`, 1 h) and `pollLimiter` (120 per minute). shortcut: in-process per replica, move to shared storage if the dashboard scales out.

`GET /api/traces/[id]`: `guard()`, UUID check (422), `pollLimiter` (429 + `Retry-After`), then `api.trace(id)` reduced to exactly `{id, status, completeness, anomalies, incident_id}` or the forwarded error (Req 19.11).

### Polling (Req 19.5–19.8, CP-12)

```ts
isTraceReady(s, scenario) =
  s.status !== null && s.completeness === "complete" &&
  (scenario === "success" || s.incident_id !== null);

async function pollTrace(fetchTrace, { traceId, scenario, intervalMs = 500, deadlineMs = 10_000, sleep, now }) {
  if (traceId === null) return { kind: "no_trace_id" };            // 19.8: no request
  const deadline = now() + deadlineMs;                             // from the first poll
  let latest: TracePoll | null = null;
  while (now() < deadline) {
    const started = now();
    const r = await fetchTrace(traceId, { timeoutMs: deadline - started }); // AbortSignal.timeout(remaining)
    if (r.ok) {
      latest = r.data;
      if (isTraceReady(r.data, scenario))
        return { kind: "ready", href: scenario === "failure" ? `/incidents/${r.data.incident_id}` : `/traces/${traceId}` };
    }
    const wait = Math.max(0, started + intervalMs - now());
    if (now() + wait >= deadline) break;                           // no request after the deadline
    await sleep(wait);
  }
  return { kind: "timeout", latest };                              // 19.7: evidence actually received
}
```

`now` is `performance.now` in the browser, so network time counts against the deadline. A partial Trace, or an incident on an incomplete Trace, keeps polling and never navigates. On `timeout`, `DemoPanel` shows "Still processing" with the trace id, `latest?.completeness`, each anomaly through `explainAnomaly`, "Incident recorded: yes/no", a link to `/traces/{trace_id}` and "Check again" (which runs `pollTrace` again with a fresh deadline). If `latest` is null it says no trace data has been received yet. On `no_trace_id` it shows "The demo did not return a trace id" with "Try again".

### Component tree

```
app/layout.tsx           fonts, <AppShell>
└─ AppShell              skip link, nav (Overview, Incidents, Traces, Demo), brand mark
   ├─ / page             MetricTile×N, IncidentTable(compact), EmptyState, link to /demo
   ├─ /incidents         FilterBar (GET <form>), IncidentTable, Pager, EmptyState
   ├─ /incidents/[id]    IncidentHeader, CompletenessBanner, TraceExplorer
   ├─ /traces            FilterBar, TraceTable, Pager, EmptyState
   ├─ /traces/[id]       IncidentHeader(trace mode, link to incident), CompletenessBanner, TraceExplorer
   └─ /demo              DemoPanel
TraceExplorer ("use client")
   ├─ RewindControls     first / prev / next / last buttons + range scrubber
   ├─ Timeline           role="group", ordered list of step buttons
   ├─ EventInspector     <dl> of every field, payload in <pre>
   └─ StateDiff          Field_Diff table + missing_fields list
shared: StatusBadge, EmptyState, ErrorState ("use client", retry), Skeleton, NotFound
```

Client components are only `TraceExplorer` (and its children), `DemoPanel` and `ErrorState`. Everything else is a server component, following the verified skill guidance "Use Server Components by default" and "Push Client Components down" (`--stack nextjs`).

**FilterBar** is a plain `<form method="get">`. Submitting it writes every filter into the query string with no client code; the server page parses `searchParams` with `lib/query.ts`, so loading a URL and setting the controls produce the same request (Req 11.2, 11.3). "Clear filters" is a link to the bare path (Req 11.5). **Pager** is a "Next page" link carrying the current filters plus `cursor=<next_cursor>` (Req 11.4); "First page" drops the cursor.

**TraceExplorer** props: `events: EventView[]`, `rawStep: string | undefined`, `truncated: boolean`. It computes `snapshotsFromEvents(events)` itself (no second API response), sets the initial step with `parseStep(rawStep, events.length)`, keeps `step` in React state, and on change calls `window.history.replaceState(null, "", "?step=" + step)` (keeping other params), which updates the URL without a server round trip (Req 12.10). Keyboard: `onKeyDown` on the timeline group maps ←/→/Home/End through `stepForKey` and calls `preventDefault`; it ignores events whose target is the range input, which already handles those keys natively (Req 12.3, 12.4). The selected step button has `aria-current="step"` and the scrubber has `aria-valuetext="Step 3 of 7, state_snapshot checkout"`. With zero events it renders "No events recorded for this trace", the four buttons and the scrubber are `disabled`, and the inspector and state panes show their empty text (Req 12.13).

**EventInspector / StateDiff** render captured strings as React text children only. Payloads use `<pre>{JSON.stringify(payload, null, 2)}</pre>`. No `dangerouslySetInnerHTML`, no anchors built from captured values (Req 12.5, 21). ESLint enables `react/no-danger` as an error.

**DemoPanel** holds the two radio groups (scenario, variant), the trigger button, the result card and a "Reset this demo user" button. After a successful trigger it runs `pollTrace(getTrace, …)` (see Polling): `ready` → `router.push(href)`; `timeout` → "Still processing" with the latest evidence and "Check again"; `no_trace_id` → error with retry (Req 19.5–19.8). The result card labels the `fixed` variant as "Corrected code path: balance after failure" and uses no "verified" or "fixed" verdict wording (Req 19.12).

The panel announces progress through an `aria-live="polite"` region.

## Visual Design System

### Source

The UI/UX Pro Max skill was run locally; only the verified results below are used. No skill files are copied into the app.

| Query | Verified result used |
|---|---|
| `"developer observability incident debugging dashboard dark" --design-system` | Style: Dark Mode (OLED). Fonts: JetBrains Mono (headings, data) + IBM Plex Sans (body). Status colors green/amber/red. Avoid slow dashboards, decorative charts and hidden error states. Checklist: no emoji icons, visible focus, reduced motion, breakpoints 375/768/1024/1440. |
| `"data table keyboard" --domain ux` | Tables overflow on mobile: use horizontal scroll or a card layout. The card layout is chosen because Req 15.6 forbids horizontal page scrolling outside code blocks. |
| `"timeline scrubber keyboard" --domain ux` | Complete keyboard navigation with visible focus, tab order equal to visual order; provide a "Skip to main content" link. |
| `"server components data fetching" --stack nextjs` | Fetch in async server components, keep server components by default, push client components to the leaves. |

### Identity: "flight recorder"

Near-black graphite surfaces, like the inside of an instrument panel. One brand signal, **recorder orange `#FF7A1A`**, is used sparingly: the brand mark (a small filled circle beside the word "BlackBox", an SVG, not an emoji), the selected Step marker, the focus ring and the single primary button on `/demo`. Semantic status colors are separate from the brand and are never used decoratively. Every status color appears next to a text label and a lucide icon (Req 15.2). Monospace is used for ids, timestamps, sequences, routes and payloads.

### Tokens

Defined once in `app/globals.css` with Tailwind v4 `@theme`, which generates the utility classes (for example `bg-surface`, `text-fg-muted`, `border-control`, `ring-brand`). No inline `style` props (Req 15.7).

```css
@import "tailwindcss";

@theme {
  --color-canvas: #0B0D10;        /* page background */
  --color-surface: #13161B;       /* panes, table body */
  --color-raised: #1B1F26;        /* headers, inputs, hovered rows */
  --color-line: #2B313B;          /* decorative dividers only */
  --color-control: #646D7B;       /* input and button borders (component boundary) */
  --color-fg: #E7E9EC;            /* body text */
  --color-fg-muted: #A1A8B3;      /* secondary text */
  --color-fg-subtle: #8B939E;     /* tertiary text, placeholders */
  --color-brand: #FF7A1A;         /* brand mark, selection, focus, primary button */
  --color-brand-tint: #2A1A0C;    /* selected timeline row */
  --color-ok: #3FB950;            /* 2xx, complete */
  --color-ok-tint: #0F2417;
  --color-warn: #E3B341;          /* 4xx, incomplete, anomalies */
  --color-warn-tint: #2A2210;
  --color-incident: #FF6B6B;      /* 5xx, incident triggers */
  --color-incident-tint: #2A1416;
  --color-info: #58A6FF;          /* 3xx, out-of-order note, truncation note */
  --color-info-tint: #0E1D33;
  --font-sans: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif;
  --font-mono: "JetBrains Mono Variable", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
}

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition-duration: 0s !important; animation-duration: 0s !important; }
}
```

Fonts: npm-bundled `@fontsource/ibm-plex-sans` (weights 400, 500, 600 imported in `app/layout.tsx`) and `@fontsource-variable/jetbrains-mono`. The files ship inside `node_modules` and are bundled by the build, so neither `next build` nor the browser fetches fonts from the network. The `@theme` tokens set fallback stacks:

```css
--font-sans: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif;
--font-mono: "JetBrains Mono Variable", ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
```

### Measured contrast (Req 15.1)

Formula (WCAG 2.1): for each sRGB channel `c = v/255`, linearize `c ≤ 0.04045 ? c/12.92 : ((c+0.055)/1.055)^2.4`; relative luminance `L = 0.2126 R + 0.7152 G + 0.0722 B`; contrast `(L_lighter + 0.05) / (L_darker + 0.05)`. Values were computed with that formula.

| Foreground | on canvas `#0B0D10` | on surface `#13161B` | on raised `#1B1F26` | Use | Required |
|---|---|---|---|---|---|
| fg `#E7E9EC` | 16.00 | 14.91 | 13.59 | body text | 4.5 |
| fg-muted `#A1A8B3` | 8.12 | 7.57 | 6.90 | secondary text | 4.5 |
| fg-subtle `#8B939E` | 6.27 | 5.84 | 5.32 | tertiary text | 4.5 |
| brand `#FF7A1A` | 7.46 | 6.95 | 6.34 | focus ring, selection, mark | 3.0 (non-text) |
| ok `#3FB950` | 7.66 | 7.14 | 6.51 | status label text | 4.5 |
| warn `#E3B341` | 10.00 | 9.32 | 8.49 | status label text | 4.5 |
| incident `#FF6B6B` | 7.01 | 6.53 | 5.96 | status label text | 4.5 |
| info `#58A6FF` | 7.70 | 7.18 | 6.54 | notes | 4.5 |
| control `#646D7B` | 3.72 | 3.47 | 3.16 | input/button borders | 3.0 (non-text) |
| line `#2B313B` | 1.49 | 1.39 | 1.26 | decorative dividers only, never the only boundary of a control | — |

| Pair | Ratio | Use |
|---|---|---|
| canvas `#0B0D10` on brand `#FF7A1A` | 7.46 | primary button label |
| fg on brand-tint `#2A1A0C` | 13.79 | selected timeline row text |
| brand on brand-tint | 6.43 | selected row marker |
| incident on incident-tint `#2A1416` | 6.25 | incident badge |
| fg on incident-tint | 14.27 | text inside incident banner |
| ok on ok-tint `#0F2417` | 6.43 | ok badge |
| warn on warn-tint `#2A2210` | 8.08 | completeness banner |
| info on info-tint `#0E1D33` | 6.69 | info notes |

A first candidate `#7D8590` for fg-subtle measured 4.43 on raised and was replaced; a first candidate `#4A5260` for control borders measured 2.10 and was replaced.

### Status mapping (Req 15.2)

| Value | Color | Icon (lucide) | Label |
|---|---|---|---|
| trigger `http_5xx` | incident | `ServerCrash` | HTTP 5xx |
| trigger `exception` | incident | `Bug` | Exception |
| trigger `invariant_violation` | incident | `ShieldAlert` | Invariant violation |
| `complete` | ok | `CircleCheck` | Complete |
| `incomplete` | warn | `TriangleAlert` | Incomplete |
| status class 2xx / 3xx / 4xx / 5xx | ok / info / warn / incident | `Circle` | the code, e.g. "500" |
| status class `none` | fg-subtle | `CircleDashed` | No status |
| anomaly | warn | `TriangleAlert` | the plain-language text of Req 12.7 |

Icons beside a visible label have `aria-hidden="true"`. Icon-only buttons (rewind controls) have `aria-label` ("First step", "Previous step", "Next step", "Last step") (Req 15.4).

### Type, spacing, shape, motion

- Body 14 px IBM Plex Sans, line height 1.5; data 13 px JetBrains Mono; headings JetBrains Mono 600 at 20/16/14 px. Numbers use `tabular-nums`.
- Spacing follows a 4 px grid (Tailwind default scale); dense tables use 8 px vertical cell padding.
- Radius 6 px on panes, inputs and badges. No shadows, no gradients, no glass.
- Focus: `focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand` on every interactive element (Req 15.3).
- Motion: `transition-colors duration-150` only where state changes (row selection, button hover/press). No entrance animations, no decorative motion. Skeletons use `motion-safe:animate-pulse`. Under `prefers-reduced-motion: reduce` the global rule above sets every transition and animation to 0 s (Req 15.5).
- Breakpoints: base (375), `md` 768, `lg` 1024, `xl` 1440. Below `lg` the three detail panes stack (Req 15.6). Below `md` the incident and trace tables render as a card list.

### Wireframes

Overview `/` (desktop):

```
┌──────────┬───────────────────────────────────────────────────────────────┐
│ ● BlackBox│ Overview                                    latest event 10:15Z│
│          ├───────────────────────────────────────────────────────────────┤
│ Overview │ ┌Traces──────┐┌Incidents───┐┌Events──────┐┌Incomplete──┐       │
│ Incidents│ │ 12  (24h 12)││ 3   (24h 3)││ 48 (24h 48)││ 0 traces   │       │
│ Traces   │ └────────────┘└────────────┘└────────────┘└────────────┘       │
│ Demo     │ Incidents by trigger: HTTP 5xx 3 · Exception 0 · Invariant 0  │
│          │ Recent incidents                               View all →     │
│          │ ┌────────────┬────────┬───────────────┬──────┬───────────────┐│
│          │ │ Trigger    │ Method │ Route         │ HTTP │ Opened (UTC)  ││
│          │ │ ⊘ HTTP 5xx │ POST   │ /checkout     │ 500  │ 10:15:03      ││
│          │ └────────────┴────────┴───────────────┴──────┴───────────────┘│
│          │ [ Run the checkout demo → ]                                   │
└──────────┴───────────────────────────────────────────────────────────────┘
Empty project: "No events yet. Send events with the SDK (link to README)
or run the demo." + [ Run the demo ]
```

Incidents list `/incidents`:

```
┌───────────────────────────────────────────────────────────────────────────┐
│ Incidents                                                                 │
│ [ search trace id, route, operation ] [Trigger ▾] [Completeness ▾]         │
│ Since (UTC) [____-__-__ __:__]  Until (UTC) [____-__-__ __:__]  [Apply]   │
├────────────┬────────┬────────────┬──────┬─────────────┬──────────┬────────┤
│ Trigger    │ Method │ Route      │ HTTP │ Trace       │ Opened   │Trace id│
│ ⊘ HTTP 5xx │ POST   │ /checkout  │ 500  │ ✓ Complete  │ 10:15:03 │ 9e1f…  │
│ ⊘ HTTP 5xx │ POST   │ /checkout  │ 500  │ ⚠ Incomplete│ 10:11:40 │ 41ab…  │
├────────────┴────────┴────────────┴──────┴─────────────┴──────────┴────────┤
│ [First page]                                            [Next page →]     │
└───────────────────────────────────────────────────────────────────────────┘
No results: "No incidents match: trigger = HTTP 5xx, q = "refund"" [Clear filters]
Mobile (<768): each row becomes a card: badge line, "POST /checkout · 500",
"Opened 10:15:03 UTC · 9e1f…".
```

Incident detail `/incidents/{id}` (≥1024, three panes):

```
┌───────────────────────────────────────────────────────────────────────────┐
│ ⊘ HTTP 5xx  OPEN   POST /checkout   500   31 ms   opened 10:15:03 UTC     │
│ invariant: —      trace 9e1f… (mono)                                      │
│ ⚠ Incomplete trace: one or more events between the first and last are     │
│   missing.  (shown only when incomplete; info note when out of order)     │
├──────────────────┬───────────────────────────────┬────────────────────────┤
│ Timeline         │ Event                          │ State at step 1        │
│ [|◀][◀][▶][▶|]   │ type       state_snapshot      │ checkout · seq 2       │
│ ──●──────── 1/2  │ operation  checkout            │ field        pre → post│
│ 0 #1 request_start│ sequence   2                   │ balance  500,000 →     │
│▌1 #2 state_snap… │ event_id   3c9a…               │          350,000 changed│
│ 2 #3 request_end │ recorded   10:15:03.004Z       │ order_count 0 → 0      │
│                  │ payload                        │          unchanged     │
│                  │ ┌{ "pre": {...}, ...}┐         │ missing fields: none   │
└──────────────────┴───────────────────────────────┴────────────────────────┘
▌ = brand-orange selected-step marker. Step 0 state pane:
"No state captured yet at this step".
```

Incident detail at 375 px (stacked, same order):

```
┌─────────────────────────┐
│ ⊘ HTTP 5xx · OPEN        │
│ POST /checkout · 500     │
│ 31 ms · 10:15:03 UTC     │
├─────────────────────────┤
│ Timeline                 │
│ [|◀][◀] 1/2 [▶][▶|]      │
│ ──●────────              │
│ 0 request_start          │
│▌1 state_snapshot         │
│ 2 request_end            │
├─────────────────────────┤
│ Event (fields stacked)   │
│ payload in <pre>, scrolls│
│ horizontally inside only │
├─────────────────────────┤
│ State: balance           │
│ 500,000 → 350,000 changed│
└─────────────────────────┘
```

Demo `/demo`:

```
┌───────────────────────────────────────────────────────────────┐
│ Checkout demo                                                  │
│ A synthetic user with Rp 500,000 buys for Rp 150,000.          │
│ Scenario  (•) Failure   ( ) Success                            │
│ Variant   (•) Buggy     ( ) Fixed                              │
│ [ Run checkout ]   (primary, brand orange)                     │
├───────────────────────────────────────────────────────────────┤
│ Result: HTTP 500 · balance Rp 500,000 → Rp 350,000 · orders 0  │
│ Waiting for BlackBox to record trace 9e1f…   (aria-live)       │
│ → navigates when the trace is complete (and has its incident)  │
│ Timeout: "Still processing. Trace 9e1f… is not complete yet."  │
│   Completeness: Incomplete · Incident recorded: no             │
│   ⚠ one or more events between the first and last are missing  │
│   View trace 9e1f… →        [ Check again ]                    │
│ [ Reset this demo user ]                                       │
└───────────────────────────────────────────────────────────────┘
```

## Error Handling

| Failure | Where | Behavior | Req |
|---|---|---|---|
| Missing/unknown/ingestion key on Read_API | `require_reader` | 401 `unauthorized`, `WWW-Authenticate: Bearer`; token and hash not logged | 1.6, 1.11 |
| Read key on Collector | `require_project` | 401, nothing persisted (auth runs before any write) | 1.7 |
| Foreign or unknown id | `reads.py` | 404 `not_found`, same body for both | 1.9 |
| Bad query parameter, cursor or path UUID | query models, `decode_cursor` | 422 with `{event_index: null, field, reason}`; no `input`, `ctx` or `msg` | 2.2 |
| Invalid bootstrap read key | `validate_bootstrap_key` | API refuses to start; log names the variable only | 1.3 |
| Read-key hash collision on bootstrap | `bootstrap_project` | `BootstrapError` with a generic message; DB error text (which contains the hash) is suppressed with `from None` | 1.11 |
| Malformed stored payload (non-object `pre`/`post`, non-int `status_code`) | `_snapshot_side`, `_request_end_fields` | treated as `{}` / `null`; the event is kept | 8.2, 7.2 |
| Demo body invalid | `demo.py` handler | 422 in Error_Body shape, no input values | 16.2 |
| Concurrent trigger | `demo.py` | 429 `demo_busy`, no Demo_User created | 16.11 |
| Checkout call raises | `demo.py` | context variables reset in `finally`; the exception propagates as a 500 from the demo service; the lock is released by `async with` | 17.3 |
| SDK flush slow | `demo.py` | flush returns after at most 3 s without starting new batches; the trigger still answers; the dashboard polls | 16.7, 19.7 |
| Reset of seeded/unknown/non-demo user | `db.delete_demo_user` | 404, nothing deleted | 18.2 |
| API or Demo_Service unreachable / > 5 s | `lib/api.ts` | `Result` with 502 `upstream_unavailable`; pages show "API unreachable" + retry | 9.5, 14.2 |
| Upstream error | `lib/api.ts` | only `code`, `message`, `details` forwarded; no upstream headers | 9.4 |
| BFF rate limit | route handlers | 429 + `Retry-After`, no upstream call | 19.3 |
| Wrong content type / oversize / non-allowlisted body | route handlers | 415 / 422, no upstream call | 19.2 |
| Trace not Trace_Ready by the Poll_Deadline | `DemoPanel` | "Still processing" with the trace id, latest completeness, anomaly texts, incident yes/no, trace link and "Check again"; no fabricated data | 19.7 |
| Trigger returned `trace_id: null` | `DemoPanel` | no poll; error "The demo did not return a trace id" with retry | 19.8 |
| BFF body over 1 KiB | `lib/body.ts` | 413 `payload_too_large` (Content-Length first, then streamed count) | 19.9 |
| Limiter key map full | `lib/ratelimit.ts` | sweep expired; still full → count under `"overflow"` | 19.10 |
| Public-demo mode with a non-demo project, bad mode, or read key without `bbr_` | `lib/guard.ts` | 503 `dashboard_misconfigured` with fixed message; no telemetry | 9.7–9.10 |
| Demo enabled with missing or non-`bbk_` `SDK_PROJECT_KEY` | checkout-demo `create_app_from_env` | refuses to start; log names the variable only | 16.13 |
| Forbidden_Key as a validation field name | API, BFF, demo handlers | field reported as `"<redacted>"` | 2.8, 23.2 |
| Zero events or bad `step` | `lib/rewind.ts`, `TraceExplorer` | empty state with controls disabled; `step` clamped, missing/invalid → last Step | 12.13, 12.14 |
| Unexpected render error | `app/error.tsx` | ErrorState with retry calling `reset()` | 14.4 |
| Hostile captured strings | React text rendering | escaped; never links; `react/no-danger` lint | 21 |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

Numbering matches the CP numbers in `requirements.md`. Properties whose input space is small and finite (key kinds, demo scenario pairs) are written as "for every" over that finite set and tested exhaustively with examples instead of generators.

### Property 1: Read/ingest key separation (CP-1)

For every Project and every presented key (none, unknown, that Project's Ingestion_Key, that Project's Read_Key, another Project's Read_Key), the key authorizes a Read_API endpoint if and only if its SHA-256 equals that Project's `read_key_hash`, authorizes the Collector if and only if it equals `key_hash`, and no key authorizes both.

**Validates: Requirements 1.5, 1.6, 1.7**

**Enforced by:** `require_reader` and `require_project` each query only their own column (`auth._project_for`); `ck_projects_keys_differ`; bootstrap rejects equal keys.

### Property 2: Read isolation (CP-2)

For any data set split across Projects A and B, every Read_API response obtained with B's Read_Key equals the response obtained after deleting all of A's rows, and every A incident id and trace id returns HTTP 404 with the same body as a random unknown id.

**Validates: Requirements 1.8, 1.9, 3.1, 4.1, 5.2, 6.1, 7.5, 8.3**

**Enforced by:** every query in `reads.py` starts with `project_id = :project_id`; all joins match on `project_id`; composite foreign keys from migration `0001`; `_not_found()` used for both cases.

### Property 3: Pagination exactness (CP-3)

For any fixed data set (including rows with equal `opened_at` or `last_received_at`), any filter combination and any `limit` in 1..100, following `next_cursor` from the first Page until it is `null` returns every matching row exactly once, in the endpoint's sort order, and the concatenation equals a single unpaginated query with the same filters; `next_cursor` is non-null exactly when rows remain.

**Validates: Requirements 2.3, 2.4, 2.5, 4.1, 6.1, 6.2, 6.3, 6.4**

**Enforced by:** keyset predicate `(sort_ts, id) < (:c_ts, :c_id)` with `ORDER BY sort_ts DESC, id DESC`; `LIMIT limit + 1`; `id` as the unique tie-breaker.

### Property 4: Filter semantics (CP-4)

For any data set and any combination of `trigger`, `completeness`, `since`, `until` and `q` (including `q` with `%`, `_`, `\`, mixed case and surrounding spaces), the set of incidents returned equals the set selected by a pure-Python reference model of Requirements 4.3–4.7 and 2.6.

**Validates: Requirements 2.6, 4.3, 4.4, 4.5, 4.6, 4.7**

**Enforced by:** the incident list SQL with `_like_escape` and `ESCAPE '\'`; `SearchText` trims and bounds `q`; `since` inclusive, `until` exclusive.

### Property 5: Events order equals timeline (CP-5)

For any Trace built from permuted, partially duplicated and duplicate-sequence event sets ingested through the Collector, the events endpoint returns exactly the first `min(N, 1000)` rows of `get_timeline` in the same order with `truncated = N > 1000`, and the state endpoint returns exactly the `state_snapshot` rows among those, in the same order, with non-object `pre`/`post` replaced by `{}`.

**Validates: Requirements 7.3, 7.4, 8.1, 8.2**

**Enforced by:** both endpoints call `get_timeline(..., limit=1001)`; `_snapshot_side`.

### Property 6: Metrics ground truth (CP-6)

For any data set across two Projects and any Clock value, each overview value for a Project equals an independent SQL count (or max) over that Project's rows with the window `now - 24h <= ts <= now`.

**Validates: Requirements 3.1, 3.2**

**Enforced by:** the three aggregate queries in `reads.py`, using `app.state.clock`.

### Property 7: Field diff correctness (CP-7)

For any JSON objects `pre` and `post`, `fieldDiff(pre, post)` contains each key of the union of their keys exactly once, sorted by field name, and each entry's `change` is `added` when the key is only in `post`, `removed` when only in `pre`, `unchanged` when `jsonEqual(pre[k], post[k])`, and `changed` otherwise; `jsonEqual` ignores object key order.

**Validates: Requirements 8.1, 12.6**

**Enforced by:** `lib/diff.ts`, the only diff implementation.

### Property 8: Rewind state (CP-8)

For any event list of length `n ≥ 0` (each event any type, so snapshots are the `state_snapshot` subset), any initial `step` input (missing, integer in or out of range, negative, non-integer, `NaN`, arbitrary string) and any sequence of navigation actions (first, previous, next, last, ←, →, Home, End, scrubber value), the selected Step is `null` when `n = 0` and otherwise stays within `0..n-1`, with missing or non-integer input selecting `n - 1`; and `stateAtStep(snapshotsFromEvents(events), step)` returns the snapshot with the greatest Step not exceeding the selected Step, or none if no snapshot precedes it or `n = 0`.

**Validates: Requirements 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14**

**Enforced by:** `lib/rewind.ts` (`snapshotsFromEvents`, `clampStep`, `stepForKey`, `parseStep`, `stateAtStep`).

### Property 9: Demo balance outcomes (CP-9)

For every `(scenario, variant)` pair, on each of 5 repeats, the Demo_Trigger response and the demo database match Requirements 16.8–16.10, the seeded user's balance and order count are unchanged, and exactly one new Trace with one request_end is stored by the Collector.

**Validates: Requirements 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.10**

**Enforced by:** `demo.py` trigger, `variant_override`, `failure.request_override`, the uninstrumented outer mount.

### Property 10: Failure override scope (CP-10)

For any interleaving of concurrent checkouts with override `True`, `False` or `None`, with the global toggle enabled or disabled, a request fails the order INSERT if and only if its override is `True`, or its override is `None` and the global toggle is enabled (so `False` succeeds even with the toggle on); afterwards the global toggle state equals its state before.

**Validates: Requirements 16.5, 17.1, 17.2, 17.3, 17.4, 17.5**

**Enforced by:** `ContextVar` scoping in `failure.is_enabled`, token reset in `finally`, context copied into Starlette's worker thread, `ASGITransport` running in the caller's task.

### Property 11: No key reaches the browser (CP-11)

For every dashboard page and BFF route, no HTML document, JavaScript or CSS asset, or BFF response received by the browser contains the configured Read_Key or Ingestion_Key value, or any string matching `bb[kr]_[A-Za-z0-9_-]{20,}`.

**Validates: Requirements 9.1, 9.2, 9.3**

**Enforced by:** `lib/env.ts` and `lib/api.ts` import `server-only`; no `NEXT_PUBLIC_` variables; BFF handlers return allowlisted fields only.

### Property 12: Honest demo result (CP-12)

For any scenario, any `trace_id` (including `null`) and any sequence of poll results with generated latencies (not found, partial Trace, complete Trace without incident, incident on an incomplete Trace, Trace_Ready, upstream error, a response slower than the remaining time): with `null` no request is made and the result is `no_trace_id`; every request starts before the deadline (first poll + 10 s on the injected clock, latencies included) with an abort timeout at most the remaining time; consecutive request starts are at least `intervalMs` apart; the result is `ready` only if some fetched summary satisfied `isTraceReady` for the scenario, with the incident href for `failure` and the trace href for `success`; otherwise it is `timeout` carrying the last summary actually received (or `null`).

**Validates: Requirements 3.3, 19.5, 19.6, 19.7, 19.8**

**Enforced by:** `lib/poll.ts` with injected `sleep` and `now`; `DemoPanel` renders only `pollTrace` results.

## Testing Strategy

### Layers and tools

| Layer | Tool | Location |
|---|---|---|
| API integration (real PostgreSQL) | pytest + `TestClient`, existing `api_client`/`db_engine` fixtures | `tests/integration/` |
| Property, Python | pytest + Hypothesis on `blackbox_test_prop` (`pg_engine`) | `tests/property/` |
| Security | pytest | `tests/security/` |
| Demo service | pytest, in-process (`TestClient`, `httpx.ASGITransport`) | `tests/unit/`, `tests/integration/` |
| Dashboard pure logic | Vitest + fast-check | `apps/dashboard/lib/*.test.ts` |
| E2E | Playwright against the Compose stack | `apps/dashboard/e2e/*.spec.ts` (config `apps/dashboard/playwright.config.ts`, `testDir: "./e2e"`), so `@playwright/test` resolves from `apps/dashboard/node_modules` |

Hypothesis iterations follow the existing profiles (`ci` 200, `dev` 50, per `testing.md`). fast-check runs `numRuns: 200`. Each property test carries a comment `# Feature: incident-explorer, Property N: <title>` (or `//` in TypeScript), and each property is implemented by one property test.

### Correctness property map

| CP | Test | File | Tool |
|---|---|---|---|
| CP-1 | `test_key_separation_matrix` (5 key kinds × 7 read endpoints + Collector) | `tests/integration/test_read_auth.py` | pytest |
| CP-2 | `prop_read_isolation` | `tests/property/test_read_isolation.py` | Hypothesis |
| CP-3 | `prop_pagination_exact` (incidents and traces, generated ties) | `tests/property/test_read_pagination.py` | Hypothesis |
| CP-4 | `prop_filter_model` | `tests/property/test_incident_filters.py` | Hypothesis |
| CP-5 | `prop_events_match_timeline` (+ example with 1,001 events) | `tests/property/test_trace_events.py` | Hypothesis |
| CP-6 | `prop_overview_matches_sql` | `tests/property/test_overview.py` | Hypothesis |
| CP-7 | `prop_field_diff` | `apps/dashboard/lib/diff.test.ts` | fast-check |
| CP-8 | `prop_state_at_step` | `apps/dashboard/lib/rewind.test.ts` | fast-check |
| CP-9 | `test_demo_outcomes[scenario-variant]` × 5 repeats | `tests/integration/test_demo_trigger.py` | pytest |
| CP-10 | `prop_override_scoped` | `tests/property/test_override_scope.py` | Hypothesis + asyncio |
| CP-11 | `no keys reach the browser` | `apps/dashboard/e2e/no-keys.spec.ts` | Playwright |
| CP-12 | `prop_poll_honest` | `apps/dashboard/lib/poll.test.ts` | fast-check |

Notes on the harder ones:

- **CP-2, CP-3, CP-4, CP-6** insert generated rows directly into `projects`, `traces`, `events`, `incidents` (as `tests/security/conftest.py` does) and call the read endpoints through a `TestClient` with an injected `FixedClock`. Each example truncates first (existing property-test pattern). The reference for CP-3 is one SQL query without `LIMIT`; the reference for CP-4 is a Python filter over the generated rows.
- **CP-9** initialises the SDK with `start_sender=False`, runs the trigger through the composed demo app, then drains `get_sdk().queue` and posts the events to the real Collector via the API `TestClient`. This uses the real SDK, middleware and Collector without a network listener. `flush` is a no-op without a sender, which is fine here because the test drains the queue itself.
- **CP-12** drives `pollTrace` with a fake clock where `fetchTrace` advances `now` by a generated latency before returning; it records each start time and timeout argument and checks them against the deadline.
- **CP-10** generates a list of request specs (`override ∈ {True, False, None}`, variant), sets the global toggle from a generated bool, runs them with `asyncio.gather` through one `httpx.AsyncClient(transport=ASGITransport(...))`, and checks each response status against the rule. Each example uses a fresh SQLite file.
- **Context propagation proof** (required by decision 3): `test_override_propagates_through_asgi_transport` in `tests/unit/test_demo_context.py` sets `request_override=True` and `variant_override="fixed"`, calls `/checkout` through `ASGITransport`, and asserts a 500 with the fixed outcome; a second call without the variables returns 200, proving the reset.

### Example and edge-case tests (Req 22)

| Requirement | Test | File |
|---|---|---|
| 1.1 | migration adds column, unique and check constraints, indexes | `tests/integration/test_migrations.py` |
| 1.2, 1.3 | bootstrap idempotent; three refusal cases; caplog contains no key or hash | `tests/integration/test_bootstrap.py` (new cases) |
| 1.4 | `main(["new-read"])` prints `bbr_` + 43 chars decoding to 32 bytes | `tests/unit/test_keys.py` |
| 1.10, 2.1 | no `access-control-*` headers; POST → 405 | `tests/integration/test_reads.py` |
| 2.2, 2.3, 2.6 | 422 per class: unknown param, `limit` 0/101/"x", bad cursor (non-base64, wrong JSON shape, naive datetime), bad UUID, `since == until`, `q` of spaces or 129 chars; planted `SEEDED-SECRET-n` never in body | `tests/security/test_read_errors.py` |
| 2.7, 3.3, 4.2, 5.1, 7.1, 7.2 | exact key sets and formats for each endpoint | `tests/integration/test_reads.py` |
| 22.3 | Read_Key on Collector → 401, zero rows | `tests/integration/test_read_auth.py` |
| 16.1 | `/demo/trigger` 404 when disabled | `tests/unit/test_demo.py` |
| 16.2 | 422 for extra field, wrong enum, missing field; no value echoed | `tests/unit/test_demo.py` |
| 16.11 | concurrent trigger → 429 and user count unchanged (checkout blocked on an `asyncio.Event` to hold the lock) | `tests/unit/test_demo.py` |
| 16.12 | 201st Demo_User prunes the oldest; seeded user intact | `tests/unit/test_checkout_db.py` (new cases) |
| 18.1, 18.2, 18.3 | reset deletes one demo user; seeded/unknown → 404; platform rows unchanged | `tests/unit/test_demo.py`, `tests/integration/test_demo_trigger.py` |
| 1.1, 1.12, 3.4 | `is_demo` column default false; bootstrap sets it from `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO`; overview returns `project` | `tests/integration/test_bootstrap.py`, `tests/integration/test_reads.py` |
| 2.8, 22.9 | extra body field `api_key` and unknown query param `token` → `field: "<redacted>"`; `project_id`/`user_email` cases unchanged | `tests/unit/test_errors.py`, `tests/security/test_read_errors.py` |
| 16.13 | demo enabled with unset or `bbr_` `SDK_PROJECT_KEY` refuses to start, value not logged | `tests/unit/test_demo.py` |
| 23 | demo 422 with extra field `password` → `"<redacted>"`, fixed message | `tests/unit/test_demo.py` |
| 9.4, 9.5, 9.12, 19.2–19.4, 19.9–19.11, 23 | BFF: forwarded error shape, 502 on timeout (mocked `fetch`), 204 without parsing, allowlist, 413 by Content-Length and by streamed size, 415, limiter with injected clock (window, `Retry-After`, 10,000-key cap, sweep, overflow bucket), `clientKey` ignores XFF unless trusted and then takes the rightmost entry, poll route 120/min and exactly five fields, fixed error messages | `apps/dashboard/app/api/**/route.test.ts`, `apps/dashboard/lib/ratelimit.test.ts`, `apps/dashboard/lib/body.test.ts` |
| 9.7–9.10, 22.10 | guard: public-demo + non-demo project → 503 on a page and each BFF route; cached after success, re-verified after failure or 401; bad mode or non-`bbr_` key → 503 with no fetch; private serves data | `apps/dashboard/lib/guard.test.ts` |
| 9.11, 20.8 | `npm run build` with no `DASHBOARD_*` variables succeeds | CI `dashboard` job |
| 19.12 | demo page text contains no "verified"/"fixed" verdict wording | `apps/dashboard/e2e/demo-flow.spec.ts` |
| 11.2, 11.3 | URL round trip: `parseIncidentFilters(toHref(f))` equals `f` (fast-check) | `apps/dashboard/lib/query.test.ts` |
| 12.7 | five anomaly texts exact | `apps/dashboard/lib/anomalies.test.ts` |
| 15.1 | parse `globals.css` tokens and assert every ratio in the contrast table | `apps/dashboard/lib/contrast.test.ts` |
| 22.6 | failure/buggy trigger → incident page shows "HTTP 5xx", "Complete", balance 500,000 → 350,000; failure/fixed → 500,000 → 500,000; success → trace page without incident link | `apps/dashboard/e2e/demo-flow.spec.ts` |
| 12.5, 21 | ingest an event whose operation is `<img src=x onerror=alert(1)>`; page shows it as text, no dialog, no `<img>` | `apps/dashboard/e2e/escaping.spec.ts` |
| 15.3–15.6 | keyboard walk with visible focus; reduced-motion computed `transition-duration: 0s`; 375 px with `scrollWidth <= clientWidth` | `apps/dashboard/e2e/a11y.spec.ts` |
| 15.8 | 20 sequential requests to the demo incident page, p95 server time < 2 s | `apps/dashboard/e2e/perf.spec.ts` |
| 20.1–20.6 | `docker compose config` parsed: dashboard ports/networks and `DASHBOARD_MODE=public-demo`, checkout-demo internal only with no ports, `CHECKOUT_DEMO_ENABLED=true`, api `BLACKBOX_BOOTSTRAP_PROJECT_NAME=blackbox-demo` and `..._IS_DEMO=true`, no `docker.sock` | `tests/unit/test_compose.py` |
| 22.8 | the whole existing suite runs unchanged in CI | CI |

### CI

The existing `python` job runs the new pytest files unchanged (`pytest`). A new `dashboard` job runs on Node 24: `npm ci`, `npx tsc --noEmit`, `npx eslint .`, `npx vitest run`, and `npm run build` with no `DASHBOARD_*` variables, in `apps/dashboard`. Playwright E2E runs pre-release against `docker compose up` (per `testing.md`), not on every push.

## Deployment

### `docker-compose.yml` changes

```yaml
  api:
    environment:
      # ...existing...
      BLACKBOX_BOOTSTRAP_PROJECT_NAME: blackbox-demo     # dedicated demo project (Req 20.6)
      BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO: "true"
      BLACKBOX_BOOTSTRAP_READ_KEY: ${BLACKBOX_BOOTSTRAP_READ_KEY:?set in .env}

  checkout-demo:
    environment:
      # ...existing...
      CHECKOUT_DEMO_ENABLED: "true"
    # ports removed: reachable only from the dashboard over `internal` (Req 20.2)
    networks: [internal]

  dashboard:
    build:
      context: apps/dashboard
    environment:
      DASHBOARD_MODE: public-demo
      DASHBOARD_API_URL: http://api:8000
      DASHBOARD_API_READ_KEY: ${DASHBOARD_API_READ_KEY:?set in .env}
      DASHBOARD_DEMO_URL: http://checkout-demo:8001
      DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR: ${DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR:-20}
      DASHBOARD_TRUST_PROXY: ${DASHBOARD_TRUST_PROXY:-false}
    ports: ["3000:3000"]
    networks: [internal, public]
    depends_on: [api, checkout-demo]
```

No service mounts the Docker socket (Req 20.5). The header comment of the file changes to list the four services.

### `apps/dashboard/Dockerfile`

```dockerfile
FROM node:24-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

FROM node:24-alpine
ENV NODE_ENV=production PORT=3000 HOSTNAME=0.0.0.0 NEXT_TELEMETRY_DISABLED=1
WORKDIR /app
COPY --from=build --chown=node:node /app/.next/standalone ./
COPY --from=build --chown=node:node /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node", "server.js"]
```

Keys are runtime environment variables only. The build stage has no `ARG` or `ENV` carrying a secret and no `.env` file (excluded by `.dockerignore`); pages are `force-dynamic` and read env only per request, so `npm run build` succeeds without secrets and no key can be inlined into the build output. Fonts come from `node_modules`, so the build needs no network beyond `npm ci`. The image runs as the non-root `node` user (UID 1000).

### Private mode

`DASHBOARD_MODE=private` serves a non-demo project's real telemetry and has no in-app login. It must be deployed only behind external access control: reverse-proxy authentication or Coolify basic auth on the dashboard domain. The README states this next to the variable (Req 9.9, 20.7).

### `.env.example` additions (Req 20.3)

```
# Read-only dashboard key. Generate: python -m api.keys new-read. Must differ from the project key.
BLACKBOX_BOOTSTRAP_READ_KEY=bbr_replace-with-generated-read-key
# true marks the bootstrap project as the public demo project (Compose sets it)
BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=false
# public-demo (default, serves only an is_demo project) | private (requires external access control)
DASHBOARD_MODE=public-demo
DASHBOARD_API_URL=http://localhost:8000
DASHBOARD_API_READ_KEY=bbr_replace-with-generated-read-key
DASHBOARD_DEMO_URL=http://localhost:8001
DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR=20
# true only behind exactly one trusted reverse proxy (e.g. Coolify's)
DASHBOARD_TRUST_PROXY=false
CHECKOUT_DEMO_ENABLED=false
```

### Steering update (Req 20.4)

`security.md` Limits table: replace "`POST /demo/trigger` per IP per hour | 5" with "`DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR` demo requests per client IP per hour (default 20; one shared bucket unless `DASHBOARD_TRUST_PROXY=true`)", and replace the "isolated synthetic project" sentence with "each trigger uses a new synthetic Demo_User in the demo SQLite; the trigger has no access to platform data". `structure.md`'s Compose table gains `internal` for `dashboard` and drops port 8001 for `checkout-demo`.

### Local development

1. `docker compose up db api` (or run the API with uvicorn).
2. Run the demo outside Compose: in `examples/checkout-demo`, `CHECKOUT_VARIANT=buggy CHECKOUT_DEMO_ENABLED=true SDK_COLLECTOR_URL=http://localhost:8000 SDK_PROJECT_KEY=<bbk key> uvicorn app:create_app_from_env --factory --port 8001`.
3. In `apps/dashboard`: set `DASHBOARD_MODE=public-demo` (with `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true` on the API) or `private`, `DASHBOARD_API_URL=http://localhost:8000`, `DASHBOARD_API_READ_KEY=<bbr key>`, `DASHBOARD_DEMO_URL=http://localhost:8001`, then `npm run dev` (run it yourself; it is a long-running process).

## Out of Scope

- AI analysis, test generation, replay, verification (later specs).
- Dependency graph, export or download bundles, second scenario, frontend events, OpenTelemetry (P1).
- User accounts, sessions, multi-tenant workspaces, project creation UI or endpoint (P2 / excluded).
- Live push (SSE/WebSocket); the dashboard polls only during the demo flow.
- Signed cursors, response caching, a shared rate-limit store (each documented above as unnecessary at demo scale).
- Content-Security-Policy and other hardening headers on the dashboard (belongs to the security-and-release spec).
- Changes to the SDK, the Collector, or capture-and-ingestion tests.
- In-app user authentication; `private` mode relies on external access control.
- Fix verification or any "verified" verdict (replay-and-verification spec).
