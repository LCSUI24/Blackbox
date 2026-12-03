---
inclusion: always
---

# BlackBox — Technology Steering

## Architecture overview

```
Checkout demo (FastAPI, SQLite)
  └─ blackbox-sdk (ASGI middleware + explicit hooks)
       └─ HTTPS POST /api/v1/events/batch  {"events": [...]}
            └─ FastAPI API  ←→  PostgreSQL (platform DB)
                 ├─ ingestion, trace integrity, incident detection
                 ├─ LLM/rule adapter            (incident-to-test spec)
                 ├─ test generator              (incident-to-test spec)
                 └─ replay_jobs table
                      └─ replay-orchestrator   (network: internal, DB creds)
                           │  data-only job spec via inbox volume
                           ▼
                      replay-sandbox           (network_mode: none, no creds)
                           │  result via outbox volume
                           ▼
                      replay-orchestrator → replay_jobs row

Next.js dashboard  ←─ polling ─→  API        (incident-explorer spec)
```

No message broker (Kafka, Redis, RabbitMQ, Celery) in P0. A durable
PostgreSQL jobs table with polling is enough at demo scale.

## Layer decisions

### SDK — `packages/blackbox-sdk/`
- Pure Python. Runtime deps: `httpx` only.
- `contextvars` for trace propagation; no monkey-patching.
- Pure ASGI middleware (not `BaseHTTPMiddleware`). It wraps `send` to read
  the status from `http.response.start`, reads the route template from
  `scope["route"].path` after routing, and records method, status,
  duration (monotonic clock) and trace context. It never uses the
  resolved URL path; unmatched routes are recorded as `"<unmatched>"`.
- Every instrumentation call is wrapped so that any SDK failure is
  swallowed and counted. The original response messages are always
  forwarded unchanged and the original exception is re-raised with a bare
  `raise`.
- Public surface: `init(...)`, `BlackBoxMiddleware`,
  `record_event(operation, payload)`, `capture_state(operation, pre, post)`,
  `report_invariant_violation(invariant_id, details)`, `get_drop_count()`.
- Payload fields are kept only if declared in an explicit per-operation
  safe-field schema (`{operation: {field: type}}`). Undeclared operations
  and fields are dropped. Then the shared recursive forbidden-key redaction
  runs. Both happen before the event enters the queue.
- Bounded non-blocking queue; when full, drop and count. Never block.

### Backend API — `services/api/`
- FastAPI + Pydantic v2 + SQLAlchemy 2 (async) + Alembic.
- All REST under `/api/v1/`. Error body shape is the same everywhere:
  `{"error": {"code", "message", "details": [{"event_index", "field",
  "reason"}]}}`. Error bodies and logs never echo input values.
- Project keys are 256-bit random tokens. The server stores
  `SHA-256(key)` and looks it up by an indexed column with a constant-time
  compare. bcrypt is not used: it is meant for low-entropy passwords and
  would add about 250 ms per batch.
- Projects are provisioned locally. On startup, the API upserts a project
  from `BLACKBOX_BOOTSTRAP_PROJECT_KEY` if that variable is set. There is
  no public project-creation endpoint in P0.
- Inbound events forbid unknown fields. A client-supplied `project_id` is
  rejected with 422; ownership comes only from the authenticated key.
- Batch is validated fully before any write, then persisted in one
  transaction and committed before the 202 response.
- The shared redaction module from `blackbox-sdk` is the single
  implementation, imported by the API (path dependency).

### Storage
- **Platform:** PostgreSQL 16. Tenant-owned rows use composite keys that
  start with `project_id`: `traces (project_id, id)`,
  `events (project_id, event_id)`, `incidents (project_id, trace_id)`.
  Foreign keys are composite, so a row can never reference another
  project's row.
- **Demo fixture:** SQLite, one file per run, deleted afterwards.
- Platform DB and fixture DB never share a connection, volume or
  credentials.

### Frontend — `apps/dashboard/` (deferred to incident-explorer spec)
- Next.js (App Router), TypeScript strict, Tailwind. Dark theme, accessible
  contrast, keyboard navigation, polling only.
- UI design skills under `.kiro/steering/` are `inclusion: manual` until
  dashboard work starts.

### AI adapter (incident-to-test spec)
- Provider-agnostic; key from env. Validated Pydantic output only:
  `hypothesis`, `evidence_ids[]`, `confidence`, `missing_context[]`.
- Unknown evidence IDs are rejected. If the model is unavailable or the
  output is invalid, use the labeled rule-based fallback
  (`source: "rules"`).
- Hard cap: 50 calls per project per 24 h; the excess falls back to rules.
- Input is already-redacted stored payloads; captured text is data, never
  instructions.

### Test generator (incident-to-test spec)
- Renders a fixed, reviewed pytest template. No LLM-generated code.
- P0 adapter: `checkout_v1` only; anything else returns 422.
- Test and fixture are SHA-256 hashed; output is byte-identical for
  identical input.

### Replay (replay-and-verification spec)
- **replay-orchestrator**: polls `replay_jobs`, has DB credentials and the
  internal network. It writes a data-only job spec (code version enum,
  template id, fixture JSON, expected hashes) to the `replay-inbox` volume
  and reads results from `replay-outbox`. It has no Docker socket.
- **replay-sandbox**: `network_mode: none`, non-root, read-only root and
  code, tmpfs scratch, 256 MB RAM, 0.5 CPU, 30 s timeout per run. It has
  no DB credentials and no Docker socket. It mounts the inbox read-only and
  the outbox read-write. It re-renders the test from its bundled template,
  checks the hashes, runs it as a subprocess against the bundled `buggy` or
  `fixed` module, and deletes the fixture. It never executes code read from
  the inbox.
- If hosted isolation cannot be verified, public execution is disabled and
  the UI shows recorded evidence labeled as recorded.

### Deployment
- One `docker-compose.yml`, also used by Coolify.
- Services are added only when their code exists. capture-and-ingestion
  defines `db`, `api`, `checkout-demo`; later specs add `dashboard`,
  `replay-orchestrator`, `replay-sandbox`.
- `db` and the replay services sit on an internal network only. No
  container mounts the host Docker socket.
- `.env.example` lists every variable; `.env` is gitignored.

## Trace integrity (R4)
- Timeline order: `sequence ASC, received_at ASC` within a trace.
- A trace is `complete` only if it has `request_start` at sequence 1, a
  `request_end`, contiguous sequences `1..request_end.sequence`, no
  duplicate sequences and no unresolved parent references. Otherwise it is
  `incomplete` and the anomalies are stored on the trace.
- Late events and late parents are accepted; completeness is recomputed
  for every batch touching the trace. Out-of-order arrivals are counted,
  not reordered.

## Incident triggers
An incident (one per project and trace) opens when any of these is
ingested: an `exception` event (unhandled), a `request_end` with status
≥ 500 (handled 5xx), or a `domain_event` with operation
`invariant_violation`.

## Runtime versions
Python 3.12, Node.js 24 LTS, current stable Next.js (App Router), PostgreSQL 16, pytest 8, Hypothesis 6.

## P0 dependency blocklist
Redis, Kafka, RabbitMQ, Celery, OpenTelemetry SDK, React Flow, Docker
socket proxies, any LLM SDK that bundles its own HTTP client.

## Open decisions (record in `docs/kiro-usage.md`)
Model provider and key source, Coolify host, student eligibility.