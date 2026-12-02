# Implementation Plan: capture-and-ingestion

## Overview

Python 3.12 throughout (FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, httpx, pytest 8, Hypothesis 6). The plan builds one vertical slice first: scaffolding → checkout demo with characterization and regression tests → shared redaction and safe-field schema → SDK runtime → API schema, auth and batch pipeline → trace integrity → incident triggers → end-to-end slice test → retention → security tests. Every implementation task carries its own tests as the sub-task directly after it, before the next checkpoint. No frontend, AI adapter, test generator, replay, P1 or P2 work.

## Tasks

- [x] 1. Scaffold repository, packages and Compose
  - [x] 1.1 Create repo layout, tooling and test configuration
    - Create `packages/blackbox-sdk/`, `services/api/`, `examples/checkout-demo/{buggy,fixed}/`, `tests/{unit,property,integration,security}/`
    - Root `pyproject.toml`: ruff (rules `E,F,I,N,UP,S,B`, line length 88), mypy `strict` for SDK and API, pytest `testpaths = ["tests"]`
    - `tests/conftest.py`: register Hypothesis profiles `ci` (`max_examples=200`) and `dev` (50), selected by `HYPOTHESIS_PROFILE`
    - `.gitignore` adds `.env`, `*.db`, `__pycache__/`, `.mypy_cache/`, `.ruff_cache/`, `dist/`, `*.egg-info/`
    - `.github/workflows/ci.yml`: ruff check, ruff format --check, mypy, pytest with a `postgres:16` service container and `HYPOTHESIS_PROFILE=ci`
    - _Requirements: 1.6, 2.5, 13.10_
  - [x] 1.2 Create the SDK package skeleton
    - `packages/blackbox-sdk/pyproject.toml` (name `blackbox-sdk`, Python ≥ 3.12, runtime dependency `httpx` only) and an empty `blackbox/__init__.py`; public exports are added by the tasks that implement them
    - _Requirements: 4.1, 10.2_
  - [x] 1.3 Create the API service skeleton
    - `services/api/pyproject.toml` (fastapi, pydantic v2, pydantic-settings, sqlalchemy[asyncio], asyncpg, alembic, httpx; `blackbox-sdk` as a path dependency; no bcrypt)
    - `api/main.py` app factory mounting an empty `/api/v1` router; `services/api/Dockerfile`
    - No project-creation route exists anywhere
    - _Requirements: 10.2, 11.13_
  - [x] 1.4 Write `docker-compose.yml` and `.env.example`
    - Services `db` (`postgres:16-alpine`, internal network, named volume), `api` (port 8000, internal + public, runs `alembic upgrade head` on start), `checkout-demo` (port 8001, `CHECKOUT_VARIANT=buggy|fixed`, collector URL `http://api:8000`, `SDK_ALLOW_INSECURE_HTTP=true`); no dashboard, worker or replay services; no Docker socket mount
    - `SDK_ALLOW_INSECURE_HTTP=true` appears only in Compose; `.env.example` lists every variable with placeholder values (`BLACKBOX_DATABASE_URL`, `BLACKBOX_BOOTSTRAP_PROJECT_NAME`, `BLACKBOX_BOOTSTRAP_PROJECT_KEY`, `SDK_COLLECTOR_URL`, `SDK_PROJECT_KEY`, `CHECKOUT_VARIANT`)
    - `examples/checkout-demo/Dockerfile`; the demo's SQLite file lives in the container, never on a volume shared with `db`
    - _Requirements: 1.6, 2.5, 8.10_

- [x] 2. Build the checkout demo with characterization and regression tests
  - [x] 2.1 Implement shared `db.py` and `failure.py`
    - `examples/checkout-demo/db.py`: per-run SQLite path, `connect()`, schema for `users` and `orders`, `seed_user(balance=500_000)` with UUID `00000000-0000-0000-0000-000000000001`, `read_balance`, `count_orders`, `insert_order`
    - `examples/checkout-demo/failure.py`: `OrderInsertError` and a thread-safe `fail_order_insert` toggle with `enable()`, `disable()`, `is_enabled()`; `insert_order` raises unconditionally while enabled
    - `examples/checkout-demo/testing.py`: pytest fixtures that create one SQLite file per test run in a temp dir, seed the user, delete the file afterwards, and expose `fail_order_insert` (disabled on teardown)
    - _Requirements: 1.5, 1.7, 2.5, 2.7, 3.1, 3.2, 3.3, 3.4, 3.6_
  - [x] 2.2 Implement `buggy/service.py` and `fixed/service.py`
    - Each file contains only `checkout(user_id, amount)`: buggy commits the debit, then inserts the order in a second transaction; fixed does both in one transaction so the failure rolls back the debit
    - _Requirements: 1.2, 1.6, 2.2, 2.6_
  - [x] 2.3 Implement the shared `app.py` factory and `POST /checkout`
    - `create_app(variant)` selects the matching `service.checkout`; `CHECKOUT_VARIANT` read through a small pydantic-settings `config.py`
    - `CheckoutBody` (`user_id: UUID`, `amount: int`); handler catches `OrderInsertError` and returns a handled HTTP 500, otherwise 200
    - _Requirements: 1.1, 1.3, 2.1, 2.3, 3.5_
  - [x] 2.4 Write characterization tests and the shared regression test (CP-11)
    - `tests/unit/test_checkout_demo.py`: `test_buggy_characterization` (500, balance 350,000, 0 orders) and `test_fixed_characterization` (500, balance 500,000, 0 orders), each parametrized over 5 repeats with a fresh SQLite file
    - `test_failure_toggle`: enable → 500, disable within the same session → 200 and one order
    - `examples/checkout-demo/regression/test_failed_checkout_keeps_balance.py`: one identical test asserting status 500, then balance 500,000, then 0 orders; it sits outside `testpaths` so the default run stays green
    - `tests/unit/test_regression_outcome.py`: runs the regression test in a pytest subprocess per variant, 5 times each; asserts buggy fails with `AssertionError` on the balance assertion line and fixed exits 0
    - **Property 11: CP-11 Checkout Characterization and Regression**
    - _Requirements: 1.3, 1.4, 2.3, 2.4, 3.2, 3.4, 3.5, 18.1, 18.2, 18.3, 18.4, 18.5, 18.6_

- [x] 3. Checkpoint - Checkout demo
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Shared redaction module and safe-field schema filter
  - [x] 4.1 Implement `blackbox/redaction.py`
    - `redact(obj)` removes every Forbidden_Key (normalized: lowercase; `-`, `.`, space → `_`; equals a word or ends with `_word`) at any depth in dicts and in dicts inside lists; raises `DepthExceeded` above depth 16; logs only the count of removed keys
    - _Requirements: 9.2, 9.3, 9.4, 10.2_
  - [x] 4.2 Write redaction tests (CP-1, CP-2)
    - `tests/unit/test_redaction.py`: nested and list-nested secrets (`api_key`, `Set-Cookie`, `X.Auth`, `db password`), safe look-alikes kept (`keyboard`, `monkey`, `pinned`), depth 17 raises, log carries the count and no values
    - `tests/property/test_redaction.py`: `prop_redaction_complete` — **Property 1: CP-1 Redaction Completeness**; `prop_redaction_preserves_safe` against a reference stripper — **Property 2: CP-2 Redaction Preserves Safe Keys**
    - _Requirements: 9.2, 9.3, 9.4, 10.1, 17.1, 17.2_
  - [x] 4.3 Implement `blackbox/schema.py`
    - `apply_schema(operation, payload, safe_fields)` returns `None` for an undeclared operation, else `(filtered, missing_fields)`; keeps only declared fields of the declared type (`str`, `int`, `float`, `bool`); `bool` is rejected for `int`/`float`; absent or wrongly typed fields go to `missing_fields`
    - _Requirements: 7.3, 7.4, 7.5_
  - [x] 4.4 Write `apply_schema` unit tests
    - `tests/unit/test_sdk_schema.py`: undeclared field dropped, wrong type dropped and listed, `True` for an `int` field rejected, absent field listed, undeclared operation returns `None`
    - _Requirements: 7.2, 7.3, 7.4, 7.5_

- [x] 5. SDK runtime: context, queue, hooks, middleware, sender
  - [x] 5.1 Implement `blackbox/context.py` with tests
    - `ContextVar` holding `trace_id` and an `itertools.count(1)` sequence; `set_trace`, `reset_trace`, `get_trace_id`, `next_sequence`
    - `tests/unit/test_sdk_context.py`: two concurrent asyncio tasks and two threads keep independent trace IDs and counters; reset clears the trace
    - _Requirements: 6.1, 6.2, 6.5_
  - [x] 5.2 Implement `blackbox/queue.py` with tests
    - Bounded `EventQueue` (default capacity 1,000), non-blocking `enqueue` returning `False` and counting a drop when full, `drain(max_items=100)`, `count_drop(n=1)`, lock-guarded counter read by `get_drop_count()`
    - `tests/unit/test_sdk_queue.py`: overflow drops and counts without blocking, drain caps at 100
    - _Requirements: 4.10, 5.6, 8.1, 8.2, 8.9_
  - [x] 5.3 Implement `blackbox/config.py` and `init(...)` with tests
    - pydantic-settings config: `collector_url`, `project_key`, `safe_fields` (default empty), `queue_capacity=1000`, `allow_insecure_http` (also `SDK_ALLOW_INSECURE_HTTP=true`), `app_root`
    - `init` raises a configuration error when the URL scheme is not `https`, the host is not `localhost`/`127.0.0.1`, and `allow_insecure_http` is False; export `init` and `get_drop_count`
    - `tests/unit/test_sdk_config.py`: `http://api:8000` rejected without the flag, accepted with the flag or env var, `http://localhost` accepted, default schema empty
    - _Requirements: 7.1, 7.6, 8.1, 8.8, 8.9, 8.10_
  - [x] 5.4 Implement `blackbox/hooks.py` with tests
    - `_emit`: no active trace → drop and count; undeclared operation → drop and count; apply schema (to `pre` and `post` separately for `capture_state`, paths `pre.<f>`/`post.<f>`); `redact()` (depth > 16 → drop and count); stamp `event_id`, `trace_id`, next `sequence`, UTC `recorded_at`, optional `parent_event_id`; enqueue; any internal error swallowed, counted, returns `None`
    - `record_event`, `capture_state`, `report_invariant_violation` (always keeps `invariant_id`, filters `details` by the `invariant_violation` schema); export all three
    - `tests/unit/test_sdk_hooks.py`: outside-context drop, undeclared operation drop, full-queue drop, forced internal error returns `None`, `parent_event_id` carried, `missing_fields` paths, no Middleware events affected by an empty schema
    - _Requirements: 5.1, 5.2, 5.3, 5.4, 5.5, 5.6, 5.7, 6.3, 6.4, 7.2, 7.5, 7.6, 7.7, 9.1, 9.3_
  - [x] 5.5 Write property test for hooks schema enforcement (CP-3)
    - `tests/property/test_sdk_schema.py`: `prop_safe_field_schema` generates schemas and payloads, inspects the queue
    - **Property 3: CP-3 Safe-Field Schema Enforcement**
    - _Requirements: 5.2, 5.3, 7.2, 7.3, 7.4, 7.5, 7.7_
  - [x] 5.6 Implement `blackbox/exceptions.py` with tests
    - `sanitize_exception(exc, app_root)` returns class name, raising-frame file relative to `app_root`, function and line only
    - `tests/unit/test_sdk_exceptions.py`: message, args and locals containing `SEEDED-SECRET-1` never appear in the output
    - _Requirements: 9.5_
  - [x] 5.7 Implement `blackbox/middleware.py`
    - Pure ASGI `BlackBoxMiddleware` as in the design: non-HTTP scopes pass through; `request_start` at sequence 1; `wrapped_send` records status from `http.response.start` and forwards every message unchanged; `request_end` with `method`, `route` (`scope["route"].path` or `"<unmatched>"`), `status_code`, monotonic `duration_ms` on every path; unhandled exception → `exception` event, `request_end` with 500 if no response started, bare `raise`; every instrumentation call wrapped in `_safe`; never reads body, query string, headers, cookies, client IP or user agent; export it
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.9, 4.10, 9.6_
  - [x] 5.8 Write middleware tests
    - `tests/integration/test_middleware.py` (in-process ASGI app, captured queue): `test_route_template_recorded` (`/users/{user_id}`, not `/users/42`; `<unmatched>` for 404), status read from `send`, handled 500 recorded, unhandled exception emits `exception` + `request_end` 500 and re-raises the same object, lifespan passthrough, no header/query/body fields in any event
    - _Requirements: 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 9.6_
  - [x] 5.9 Write property test for sequence monotonicity (CP-7)
    - `tests/property/test_sdk_sequence.py`: `prop_sequence_monotonic` drives generated hook-call lists through the middleware across concurrent requests; each `trace_id` has sequences exactly `1..N`
    - **Property 7: CP-7 Sequence Monotonicity**
    - _Requirements: 4.2, 6.2, 6.5_
  - [x] 5.10 Implement `blackbox/sender.py` and start it from `init`
    - Daemon `BatchSender` thread with one reusable `httpx.Client`; drains up to 100 events; `POST {"events": [...]}` with `Authorization: Bearer <key>`; one retry on 5xx, connect error or timeout, then drop and count; 4xx drops and counts without retry; logs status or error class plus count only; best-effort flush at exit
    - _Requirements: 8.3, 8.4, 8.5, 8.6, 8.7_
  - [x] 5.11 Write sender tests
    - `tests/unit/test_sdk_sender.py` with `httpx.MockTransport` and direct `_flush()` calls (no sleeps): body shape and auth header, 5xx retried once then dropped, connect error retried once, 4xx no retry, `caplog` contains no key and no payload value
    - _Requirements: 8.3, 8.4, 8.5, 8.6_
  - [x] 5.12 Wire the SDK into the checkout demo
    - `app.py` calls `init` with `safe_fields={"checkout": {"balance": "int", "order_count": "int"}}`, installs `BlackBoxMiddleware`, and calls `capture_state("checkout", pre, post)` after every checkout; task 2.4 tests still pass
    - _Requirements: 1.8, 2.8_
  - [x] 5.13 Write SDK non-interference tests (CP-9)
    - `tests/integration/test_sdk_noninterference.py`: `test_sdk_noninterference_{hook,queue,sender,middleware}` inject a hook exception, a full queue, a failing sender and a raising instrumentation step; status, headers and body equal the uninstrumented app; an unhandled exception is the same object
    - **Property 9: CP-9 SDK Non-Interference**
    - _Requirements: 4.8, 4.9, 5.7, 8.7_

- [x] 6. Checkpoint - SDK
  - Ensure all tests pass, ask the user if questions arise.

- [x] 7. API foundation: config, schema, bootstrap, auth
  - [x] 7.1 Implement API config, database session and Clock
    - `api/config.py` (pydantic-settings), `api/database.py` (async engine and session factory), `api/clock.py` (`Clock` protocol, `SystemClock`; tests use a fixed clock)
    - `tests/integration/conftest.py`: real PostgreSQL from `BLACKBOX_TEST_DATABASE_URL`, `alembic upgrade head` once, tables truncated per test, app client with injected clock
    - _Requirements: 6.6, 13.10_
  - [x] 7.2 Write Alembic migration `0001_initial_capture_ingestion` and Core table metadata
    - DDL exactly as in the design: `projects` (`key_hash` unique), `traces` PK `(project_id, id)` plus unique `id`, `events` PK `(project_id, event_id)` with composite FK to `traces`, no FK on `parent_event_id`, timeline index `(project_id, trace_id, sequence, received_at, event_id)`, `incidents` unique `(project_id, trace_id)` with composite FK; CHECK constraints instead of ENUMs; `ON DELETE CASCADE` chain
    - `api/tables.py`: SQLAlchemy Core `Table` definitions matching the migration
    - _Requirements: 12.1, 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.10, 14.1_
  - [x] 7.3 Write schema tests (CP-8 database example)
    - `tests/integration/test_isolation.py`: `test_cross_project_fk_rejected` (an event of project B pointing at A's trace fails the composite FK), same trace UUID in two projects rejected, upgrade and downgrade run cleanly
    - **Property 8: CP-8 Project Isolation (database example)**
    - _Requirements: 13.4, 13.5, 16.2_
  - [x] 7.4 Implement bootstrap upsert and key generator
    - Lifespan bootstrap: refuse to start when `BLACKBOX_BOOTSTRAP_PROJECT_KEY` lacks `bbk_` (log the variable name only); upsert by `SHA-256(key)` with `ON CONFLICT (key_hash)`
    - `python -m api.keys new`: prints one `bbk_` + `secrets.token_urlsafe(32)` key, stores nothing
    - _Requirements: 11.10, 11.11, 11.12, 11.13_
  - [x] 7.5 Write bootstrap tests
    - `tests/integration/test_bootstrap.py`: `test_bootstrap_upsert` (two starts → one row, plaintext key absent from the DB), `test_bootstrap_bad_prefix` (startup fails, log has the name and not the value), key generator format and length
    - _Requirements: 11.10, 11.11, 11.12_
  - [x] 7.6 Implement shared error shape and auth dependency
    - `api/errors.py`: handlers producing `{"error": {"code", "message", "details": [{"event_index", "field", "reason"}]}}`; Pydantic errors reduced to path and reason, never `input` or `ctx`
    - `api/auth.py`: bearer token → SHA-256 → indexed `key_hash` lookup → `hmac.compare_digest`; returns `project_id`; missing or unknown → 401
    - _Requirements: 10.5, 11.2, 11.3, 11.8_
  - [x] 7.7 Write auth tests
    - `tests/integration/test_collector.py::test_auth_401`: missing header, wrong scheme, unknown key → 401 in the shared error shape, zero rows written, key absent from logs
    - _Requirements: 10.5, 11.3, 11.8_

- [x] 8. Batch ingestion endpoint
  - [x] 8.1 Implement inbound Pydantic schemas
    - `api/schemas/events.py`: `EventType`, `InboundEvent` and `EventBatch` with `extra="forbid"`, 1–100 events, `operation` 1–128 chars, `sequence ≥ 1`, UTC `recorded_at`, validator for `safe_payload` depth ≤ 16 and serialized size ≤ 32 KiB
    - _Requirements: 11.1, 11.6, 11.7_
  - [x] 8.2 Write schema validation tests
    - `tests/unit/test_collector_schema.py::test_schema_422`: client `project_id`, unknown field, 0 and 101 events, 129-char operation, depth 17, 33 KiB payload, bad UUID → 422 with `event_index`/`field`/`reason`; a planted `SEEDED-SECRET-2` value never appears in the body
    - _Requirements: 11.6, 11.7, 11.8, 17.3_
  - [x] 8.3 Implement body-size guard and rate limiter
    - Size guard before parsing (`Content-Length` or streamed bytes > 1 MiB → 413); in-process sliding window per `project_id` on the injected Clock, > 60 batches / 60 s → 429 with `Retry-After`, with the comment `shortcut: per-replica in-process limiter, move to PostgreSQL if the API scales out`
    - _Requirements: 11.4, 11.5_
  - [x] 8.4 Write size and rate-limit tests
    - `tests/integration/test_collector.py`: `test_size_413` (nothing written), `test_rate_limit_429` (61st batch in 60 s refused with `Retry-After`, earlier rows unchanged, window reopens after the clock advances)
    - _Requirements: 11.4, 11.5_
  - [x] 8.5 Implement the ingestion writer and `POST /api/v1/events/batch`
    - Pipeline order from the design: size → auth → rate limit → validate → `redact()` every `safe_payload` → ownership check (trace owned by another project → 409 `trace_conflict`, nothing written, no foreign data in the body) → one transaction: trace upsert, `INSERT … ON CONFLICT (project_id, event_id) DO NOTHING RETURNING`, `received_at` from the Clock → commit → 202 `{"accepted", "duplicates"}` counting DB conflicts and intra-batch repeats
    - Every query filters by the authenticated `project_id`; the pre-redaction payload is never written or logged
    - _Requirements: 6.6, 10.1, 10.3, 10.4, 11.9, 12.1, 12.2, 12.3, 12.4, 13.8, 16.1, 16.2, 16.4_
  - [x] 8.6 Write ingestion integration tests
    - `tests/integration/test_ingestion.py`: 202 counts, `test_dedup_duplicate_event` (re-post → no second row, stored row unchanged), intra-batch duplicate stored once, 409 cross-project with zero writes, forced failure mid-transaction leaves zero rows, redacted payload stored, `received_at` equals the injected clock
    - _Requirements: 6.6, 10.1, 10.3, 10.4, 11.9, 12.2, 12.3, 12.4, 13.8, 16.2_
  - [x] 8.7 Write property test for deduplication (CP-4)
    - `tests/property/test_ingestion.py`: `prop_no_duplicate_storage` submits generated events any number of times in any batching against PostgreSQL
    - **Property 4: CP-4 Deduplication Idempotence**
    - _Requirements: 12.1, 12.2, 12.3, 12.4_
  - [x] 8.8 Write property test for project isolation (CP-8)
    - `tests/property/test_isolation.py`: `prop_project_isolation` interleaves two projects' batches; no row references or alters the other project's rows; shared `trace_id` → 409 with nothing written
    - **Property 8: CP-8 Project Isolation**
    - _Requirements: 11.9, 16.1, 16.2, 16.4_

- [x] 9. Trace integrity
  - [x] 9.1 Implement `api/integrity.py`
    - Pure `recompute(events)` returning `(completeness, sorted anomalies)` for `missing_start`, `missing_end`, `duplicate_sequence`, `sequence_gap`, `missing_parent`, with parents resolved only within the same project and trace
    - _Requirements: 15.1, 15.2, 15.3, 16.3_
  - [x] 9.2 Write property test for completeness (CP-6)
    - `tests/property/test_integrity.py`: `prop_completeness_exact` compares `recompute` with a reference model over generated sets with gaps, duplicates, missing ends and dangling parents
    - **Property 6: CP-6 Completeness Exactness**
    - _Requirements: 15.1, 15.2, 15.3_
  - [x] 9.3 Wire integrity into the writer and add the timeline query
    - For every touched trace in the same transaction: recompute from all stored events, set `completeness`, `anomalies`, `status`, `started_at`, `ended_at`, `last_received_at`; increment `out_of_order_count` when an arriving sequence is below `max_sequence_seen`
    - `api/timeline.py`: events of one trace ordered by `sequence, received_at, event_id`, filtered by `project_id`
    - _Requirements: 13.2, 13.7, 15.4, 15.5, 15.6_
  - [x] 9.4 Write trace-integrity integration tests
    - `tests/integration/test_integrity.py`: `test_sequence_gap`, `test_duplicate_sequence` (both rows stored), `test_out_of_order` (count incremented, rows not reordered), `test_late_parent` (incomplete, then complete once the parent arrives), cross-project parent stays `missing_parent`
    - _Requirements: 15.2, 15.3, 15.4, 15.6, 16.3_
  - [x] 9.5 Write property test for arrival-order independence (CP-5)
    - `tests/property/test_timeline.py`: `prop_timeline_order_independent` shuffles and splits one trace's events into batches; timeline order, `completeness` and `anomalies` are identical
    - **Property 5: CP-5 Arrival-Order Independence**
    - _Requirements: 13.7, 15.5_

- [x] 10. Incident detection
  - [x] 10.1 Implement `api/incidents.py` and wire it into the writer
    - For each touched trace, find the earliest-sequence trigger among stored events (`exception`, `request_end` with `status_code ≥ 500`, `domain_event` `invariant_violation`); upsert with `ON CONFLICT (project_id, trace_id) DO UPDATE SET last_seen_at`; set `invariant_id` when the opening trigger is an invariant violation
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5_
  - [x] 10.2 Write incident example tests
    - `tests/integration/test_incident.py`: `test_incident_http5xx` (`trigger='http_5xx'`), `test_incident_exception`, `test_incident_invariant` (`invariant_id` set), `test_incident_http200` and a 404 trace → no incident, second trigger in a later batch updates `last_seen_at` and keeps `trigger`
    - _Requirements: 1.9, 14.2, 14.3, 14.4, 14.5_
  - [x] 10.3 Write property test for incident triggers (CP-10)
    - `tests/property/test_incident.py`: `prop_incident_trigger` over generated event sets and batchings; exactly one incident iff at least one trigger
    - **Property 10: CP-10 Incident Trigger Correctness**
    - _Requirements: 14.2, 14.4, 14.5_

- [x] 11. Checkpoint - API ingestion
  - Ensure all tests pass, ask the user if questions arise.

- [x] 12. Write the vertical-slice integration test
  - `tests/integration/test_vertical_slice.py`: buggy checkout app with the real SDK, sender pointed at the in-process API on real PostgreSQL, `fail_order_insert` enabled; after an explicit flush assert 3 events (`request_start`, `state_snapshot` with pre 500,000 / post 350,000, `request_end` 500) on one trace, trace `complete`, one incident with `trigger='http_5xx'`; the fixed variant also opens an `http_5xx` incident with post balance 500,000
  - _Requirements: 1.8, 1.9, 2.8, 4.6, 5.2, 8.3, 10.1, 13.8, 14.2, 15.1_

- [x] 13. Retention
  - [x] 13.1 Implement `api/retention.py` and the hourly task
    - `purge_expired(session, now)` deletes traces whose `last_received_at` is older than 7 days (events and incidents cascade); an `asyncio` task in the lifespan runs it hourly with the injected Clock
    - _Requirements: 13.9_
  - [x] 13.2 Write the retention test
    - `tests/integration/test_retention.py::test_retention_purge`: a trace at 7 days + 1 s is deleted with its events and incident; one at 6 days stays
    - _Requirements: 13.9_

- [x] 14. Security tests
  - [x] 14.1 Write the SDK seeded-secret leakage test
    - `tests/security/test_leakage.py::test_seeded_secret_leakage_sdk`: `SEEDED-SECRET-<n>` planted in undeclared fields, Forbidden_Keys at depth, exception message, request body, headers, query string and cookies; none appear in the queue, the captured outgoing batch or `caplog`
    - _Requirements: 9.5, 9.6, 17.1_
  - [x] 14.2 Write the API seeded-secret leakage test
    - `tests/security/test_leakage.py::test_seeded_secret_leakage_api`: planted values under Forbidden_Keys at any depth posted directly; absent from stored rows, 202 response and API logs; an invalid batch with planted values returns a 4xx body without them
    - _Requirements: 10.3, 10.5, 17.2, 17.3_
  - [x] 14.3 Write the cross-project security test
    - `tests/security/test_isolation.py`: project B cannot attach events to A's trace (409), cannot resolve a parent in A (`missing_parent`), a client `project_id` is rejected (422), and A's rows are byte-identical before and after
    - _Requirements: 16.1, 16.2, 16.3, 16.4_

- [x] 15. Final checkpoint
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- All tasks are required; tests sit in the sub-task right after the code they cover.
- Property tests use the Hypothesis profiles from task 1.1 (`ci` 200, `dev` 50) and are tagged `# Feature: capture-and-ingestion, Property N`.
- The regression test lives outside `testpaths` because it must fail on buggy; task 2.4 asserts that outcome through a subprocess, which is the shape the later replay spec reuses.
- Migrations are never edited after creation; later schema changes get new files.
- Tests inject the Clock and ID values; no unseeded `uuid4()`, `datetime.now()` or sleeps in test code.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1", "1.2", "1.3", "1.4"] },
    { "id": 1, "tasks": ["2.1"] },
    { "id": 2, "tasks": ["2.2"] },
    { "id": 3, "tasks": ["2.3"] },
    { "id": 4, "tasks": ["2.4"] },
    { "id": 5, "tasks": ["3"] },
    { "id": 6, "tasks": ["4.1", "4.3", "5.1", "5.2", "5.6"] },
    { "id": 7, "tasks": ["4.2", "4.4", "5.3"] },
    { "id": 8, "tasks": ["5.4"] },
    { "id": 9, "tasks": ["5.5", "5.7"] },
    { "id": 10, "tasks": ["5.8", "5.9", "5.10"] },
    { "id": 11, "tasks": ["5.11", "5.12"] },
    { "id": 12, "tasks": ["5.13"] },
    { "id": 13, "tasks": ["6"] },
    { "id": 14, "tasks": ["7.1"] },
    { "id": 15, "tasks": ["7.2"] },
    { "id": 16, "tasks": ["7.3", "7.4", "7.6", "8.1"] },
    { "id": 17, "tasks": ["7.5", "7.7", "8.2", "8.3"] },
    { "id": 18, "tasks": ["8.4", "8.5"] },
    { "id": 19, "tasks": ["8.6", "8.7", "8.8", "9.1"] },
    { "id": 20, "tasks": ["9.2", "9.3"] },
    { "id": 21, "tasks": ["9.4", "9.5", "10.1"] },
    { "id": 22, "tasks": ["10.2", "10.3"] },
    { "id": 23, "tasks": ["11"] },
    { "id": 24, "tasks": ["12", "13.1", "14.1"] },
    { "id": 25, "tasks": ["13.2", "14.2", "14.3"] },
    { "id": 26, "tasks": ["15"] }
  ]
}
```
