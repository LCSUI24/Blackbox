# Implementation Plan: incident-explorer

## Overview

Python 3.12 for the API and the checkout demo (FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, pytest 8, Hypothesis 6). TypeScript strict for the dashboard (current stable Next.js App Router, Tailwind v4, Vitest + fast-check, Playwright), built and run on Node.js 24 LTS (`node:24-alpine`). The plan is split into four phases:

- **Phase 1 (required):** read key, demo flag and reader auth with isolation; essential read API (overview, basic incident list, incident detail, trace detail, events, state); demo backend with CP-9/CP-10.
- **Phase 2 (required):** dashboard scaffold (tokens, fontsource fonts, server-only client, mode/prefix guard), overview, basic incidents list, incident detail with timeline/inspector/state diff, trace detail, demo page and BFF.
- **Phase 3 (required):** Compose integration with the demo project, Playwright E2E (three demo outcomes, no key in browser, escaping, keyboard and 375 px), security tests, capture-and-ingestion regression, docs.
- **Phase 4 (optional, marked `*`):** full filters and `q` search, trace list API and page, CP-3/CP-4, layout checks at 768/1024/1440, p95 render time, polish pass.

Every implementation sub-task is followed by the sub-task that tests it, before the phase checkpoint. The SDK, the Collector and the capture-and-ingestion tests are not modified (Req 22.8). No AI analysis, test generation, replay, P1 or P2 work. The `fixed` demo variant is a balance check of the corrected code path, not fix verification.

## Tasks

### Phase 1 — Read key, read API, demo backend

- [x] 1. Read key, demo flag and reader auth
  - [x] 1.1 Write migration `0002_read_keys` and mirror it in `tables.py`
    - `services/api/alembic/versions/0002_read_keys.py` with `down_revision = "0001_initial_capture_ingestion"`: nullable `projects.read_key_hash` text, `projects.is_demo` boolean not null server default false, `uq_projects_read_key_hash`, `ck_projects_keys_differ` (`read_key_hash IS DISTINCT FROM key_hash`), `idx_incidents_list (project_id, opened_at DESC, id DESC)`, `idx_traces_list (project_id, last_received_at DESC, id DESC)`; downgrade drops them in reverse order; migration `0001` untouched
    - `api/tables.py` gains the columns, constraints and indexes
    - _Requirements: 1.1, 1.5, 15.8_
  - [x] 1.2 Write migration tests
    - `tests/integration/test_migrations.py`: after `upgrade head` both columns, the unique constraint, the check constraint and both indexes exist; existing rows get `is_demo = false`; a project with equal `key_hash` and `read_key_hash` is rejected; downgrade to `0001` and upgrade again run cleanly
    - _Requirements: 1.1_
  - [x] 1.3 Add read-key and demo-flag config, key generator and bootstrap
    - `api/config.py`: `bootstrap_read_key: SecretStr | None = None` (`BLACKBOX_BOOTSTRAP_READ_KEY`), `bootstrap_project_is_demo: bool = False` (`BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO`)
    - `api/keys.py`: `READ_KEY_PREFIX = "bbr_"`, `new_key(prefix)`; `python -m api.keys new-read` prints one key and stores nothing; `new` unchanged
    - `api/bootstrap.py`: three refusal checks from the design (no `bbr_` prefix, project key unset, equal to project key), each logging the variable name only; existing `bbk_` check unchanged; upsert writes `read_key_hash` (`NULL` when unset) and `is_demo`; `IntegrityError` message becomes "bootstrap project conflicts with an existing project", raised `from None`
    - _Requirements: 1.2, 1.3, 1.4, 1.11, 1.12, 1.13_
  - [x] 1.4 Write bootstrap and key-generator tests
    - `tests/integration/test_bootstrap.py` (new cases): two starts with the same read key → one row with the same hash; changing the key rotates it; `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true` sets `is_demo`, unsetting it clears it; each refusal case fails startup and `caplog` holds the variable name but neither key nor hash; the existing `bbk_` refusal still holds
    - `tests/unit/test_keys.py`: `main(["new-read"])` prints `bbr_` + 43 chars that decode to 32 bytes
    - _Requirements: 1.2, 1.3, 1.4, 1.11, 1.12, 1.13_
  - [x] 1.5 Implement `require_reader` and query/path error fields with Forbidden_Key redaction
    - `api/auth.py`: private `_project_for(request, column)` with the bearer parsing, SHA-256 lookup on the given column and `hmac.compare_digest`; `require_project` uses `key_hash` (behavior unchanged), `require_reader` uses `read_key_hash`; nothing logged
    - `api/errors.py`: `reduce_validation_errors` strips a leading `"query"` or `"path"` from `loc` (`event_index: null`); each field segment for which `blackbox.redaction.is_forbidden` is true becomes `"<redacted>"`; `"body"` handling unchanged
    - _Requirements: 1.5, 1.6, 1.7, 1.11, 2.2, 2.8_
  - [x] 1.6 Write reader-auth and error-field tests
    - `tests/integration/test_read_auth.py`: a test-local route depending on `require_reader` returns 401 for no bearer, unknown token and the Ingestion_Key, 200 for the Read_Key; a project with `read_key_hash = NULL` cannot read; a Read_Key posted to `POST /api/v1/events/batch` gets 401 and zero rows are stored
    - `tests/unit/test_errors.py` gains query/path `loc` cases and Forbidden_Key cases (extra body field `api_key` and query param `token` → `field: "<redacted>"`; nested `events.0.access_token` → `"<redacted>"`); the existing cases stay unchanged, and `tests/unit/test_collector_schema.py` (`project_id`, `user_email`) passes unmodified
    - Run the full existing suite to confirm capture-and-ingestion tests pass unmodified
    - _Requirements: 1.5, 1.6, 1.7, 2.2, 2.8, 22.3, 22.8, 22.9_

- [x] 2. Essential read API
  - [x] 2.1 Add read schemas and the timeline limit
    - `api/schemas/reads.py`: `Page[T]`, `TraceSummary`, `IncidentItem`, `IncidentDetail`, `EventView`, `EventsResponse`, `SnapshotView`, `StateResponse`, `IncidentCounts`, `ProjectInfo`, `Overview`; query models `IncidentQuery`, `TraceQuery`, `NoQuery`, all `extra="forbid"`, with `Limit`, `Cursor` (≤ 256 chars), `SearchText` (trimmed, 1–128), `AwareDatetime`
    - `api/timeline.py`: optional `limit` argument on `get_timeline`; existing callers unchanged
    - `services/api/pyproject.toml`: raise the floor to `fastapi>=0.115`
    - _Requirements: 2.2, 2.3, 2.6, 2.7, 3.4, 4.2, 7.2, 7.3_
  - [x] 2.2 Implement the reads router with trace and incident detail
    - `api/reads.py` router included in the `/api/v1` router in `api/main.py`; only `GET` routes; no CORS middleware
    - Helpers: `_end_payload` (Request_End `LEFT JOIN LATERAL`), `_summary_select(project_id)`, `_request_end_fields` (reuses `ingestion._status_code`), `_not_found()`
    - `GET /traces/{trace_id}` and `GET /incidents/{id}` with `Depends(require_reader)`, `UUID` path ids, `NoQuery`; every query filtered by `project_id`
    - _Requirements: 1.8, 1.9, 1.10, 2.1, 2.7, 5.1, 5.2, 7.1, 7.2, 7.5_
  - [x] 2.3 Implement the events and state endpoints
    - `GET /traces/{trace_id}/events` and `/state`: 404 when the trace is not owned; `get_timeline(..., limit=1001)`, `truncated = len(rows) > 1000`; state keeps `state_snapshot` rows with `_snapshot_side` normalizing a missing or non-object `pre`/`post` to `{}`; `/state` serves API consumers (the dashboard derives snapshots from `/events`)
    - _Requirements: 7.3, 7.4, 7.5, 8.1, 8.2, 8.3_
  - [x] 2.4 Write detail-endpoint integration tests
    - `tests/integration/test_reads.py`: exact key sets and UTC/lowercase-UUID formats for trace detail, incident detail, events and state; malformed `pre`/`post` kept as `{}`; non-int `status_code` → `null`; unknown id and project A's id via project B's key both → 404 with identical bodies; bad UUID → 422 with `field: "trace_id"`/`"id"`; unknown query parameter → 422 `extra_forbidden`; POST → 405; no `access-control-*` headers
    - _Requirements: 1.8, 1.9, 1.10, 2.1, 2.2, 2.7, 5.1, 5.2, 7.1, 7.2, 7.3, 7.5, 8.1, 8.2, 8.3, 22.1_
  - [x] 2.5 Write property test for events order (CP-5)
    - `tests/property/test_trace_events.py`: `prop_events_match_timeline` ingests permuted, re-posted and duplicate-sequence event sets through the Collector; events equal `get_timeline` rows in order; state equals the snapshot subset; plus one example with 1,001 events → 1,000 items and `truncated = true`
    - **Property 5: CP-5 Events Order Equals Timeline**
    - _Requirements: 7.3, 7.4, 8.1, 8.2_
  - [x] 2.6 Implement the cursor and the basic incident list
    - `encode_cursor`/`decode_cursor` as in the design (base64url JSON `[aware ISO ts, UUID]`, ≤ 256 chars, any failure → 422 `invalid_cursor`)
    - `GET /incidents` with `limit` (1–100, default 25) and `cursor` only: ordered `opened_at DESC, id DESC`, keyset `(opened_at, id) < cursor`, `LIMIT limit + 1`; item fields of Req 4.2. Filter parameters are added in task 13.1; until then they are rejected as unknown (422)
    - _Requirements: 2.2, 2.3, 2.4, 2.5, 4.1, 4.2_
  - [x] 2.7 Write basic incident-list tests
    - `tests/integration/test_reads.py` (new cases): newest first with an `id DESC` tie-break on equal `opened_at`; `limit` respected; following `next_cursor` returns the next rows; `next_cursor` null on the last page; `limit` 0/101/"x" and a non-base64 cursor → 422 naming the parameter
    - _Requirements: 2.2, 2.3, 2.4, 2.5, 4.1, 4.2, 22.1_
  - [x] 2.8 Implement the overview endpoint
    - `GET /overview`: the three aggregate queries from the design with `now = app.state.clock.now()` and window `now - 24h <= ts <= now`, plus `project: {name, is_demo}`; zero counts included; `latest_event_at` null with no events; no SDK-side values
    - _Requirements: 3.1, 3.2, 3.3, 3.4_
  - [x] 2.9 Write property test for overview metrics (CP-6)
    - `tests/property/test_overview.py`: `prop_overview_matches_sql` over generated rows in two projects and a generated `FixedClock`; each value equals an independent SQL count/max; `project` equals the authenticated project's name and `is_demo`; the response has exactly the documented keys
    - **Property 6: CP-6 Metrics Ground Truth**
    - _Requirements: 3.1, 3.2, 3.3, 3.4_
  - [x] 2.10 Write the key-separation matrix (CP-1)
    - `tests/integration/test_read_auth.py::test_key_separation_matrix`: 5 key kinds (none, unknown, own Ingestion_Key, own Read_Key, other project's Read_Key) × every implemented read endpoint + the Collector; a key authorizes reads iff it hashes to `read_key_hash` and ingestion iff it hashes to `key_hash`; the endpoint list is a module constant that task 13.4 extends with `/traces`
    - **Property 1: CP-1 Read/Ingest Key Separation**
    - _Requirements: 1.5, 1.6, 1.7, 22.1_
  - [x] 2.11 Write property test for read isolation (CP-2)
    - `tests/property/test_read_isolation.py`: `prop_read_isolation` generates data for projects A and B; every implemented endpoint's response for B equals the response after deleting A's rows; every A incident and trace id returns 404 to B with the same body as an unknown id; the endpoint list is shared with task 2.10
    - **Property 2: CP-2 Read Isolation**
    - _Requirements: 1.8, 1.9, 3.1, 4.1, 5.2, 6.1, 7.5, 8.3, 22.2_

- [x] 3. Interactive demo backend on checkout-demo
  - [x] 3.1 Add the tri-state per-request failure override
    - `examples/checkout-demo/failure.py`: `request_override: ContextVar[bool | None]` (default `None`); `is_enabled()` returns the override when it is `True` or `False`, else the global flag; `enable()`/`disable()` unchanged
    - `tests/unit/test_checkout_demo.py` stays unmodified; new `tests/unit/test_failure_override.py`: `True` fails with the toggle off, `False` succeeds with the toggle on, `None` follows the toggle in both states, the toggle state is unchanged after the override is reset
    - _Requirements: 17.1, 17.2, 17.4, 17.5_
  - [x] 3.2 Add per-request variant, trace-id capture slot, the outer app and the key guard
    - `app.py`: both checkouts loaded in `create_app`, `variant_override` and `capture_slot` context variables, slot filled from `blackbox.context.get_trace_id()` only when set; `/checkout` responses unchanged
    - `config.py`: `demo_enabled: bool = False` (`CHECKOUT_DEMO_ENABLED`)
    - `compose(checkout_app)`: Starlette outer app with `Mount("/demo", create_demo_app(...))` before `Mount("/", checkout_app)` and the reused lifespan; `create_app_from_env()` returns the plain app unless enabled, and when enabled refuses to start if `SDK_PROJECT_KEY` is unset or lacks `bbk_` (log names the variable only); `demo.py` stub `create_demo_app` with no routes yet
    - _Requirements: 16.1, 16.4, 16.6, 16.13_
  - [x] 3.3 Write context, mounting and key-guard tests
    - `tests/unit/test_demo_context.py::test_override_propagates_through_asgi_transport`: with `request_override=True` and `variant_override="fixed"`, `/checkout` through `httpx.ASGITransport` returns 500 with the fixed balance outcome; a second call without the variables returns 200
    - `/demo/trigger` and `/demo/reset` return 404 when `CHECKOUT_DEMO_ENABLED` is unset; public `/checkout` behaves as before with the outer app
    - demo enabled with `SDK_PROJECT_KEY` unset or `bbr_…` → startup refused, `caplog` has the variable name and not the value
    - _Requirements: 16.1, 16.6, 16.13, 17.1, 17.3, 22.4_
  - [x] 3.4 Add demo-user storage and pruning to `db.py`
    - `demo_users` table; `MAX_DEMO_USERS = 200`; `create_demo_user(balance=500_000)` inserts and prunes the oldest by `rowid` (orders, `demo_users`, `users`) in one commit; `delete_demo_user(user_id)` deletes only ids present in `demo_users` and returns `False` for the seeded user, non-demo users and unknown ids
    - _Requirements: 16.3, 16.12, 18.1, 18.2_
  - [x] 3.5 Write demo-user storage tests
    - `tests/unit/test_checkout_db.py` (new cases): the 201st Demo_User prunes the oldest and its orders; the seeded user's balance and orders are intact; `delete_demo_user` refuses the seeded and unknown users and a `users` row absent from `demo_users`, and deletes nothing
    - _Requirements: 16.12, 18.1, 18.2, 22.4_
  - [x] 3.6 Implement `/demo/trigger` and `/demo/reset`
    - `demo.py`: `TriggerBody`, `ResetBody`, `TriggerResult`; `asyncio.Lock` with `locked()` → 429 `demo_busy` before any Demo_User is created; context variables set (`True` for failure, `False` for success) and reset in `finally`; in-process `POST /checkout` via `httpx.ASGITransport`; `asyncio.to_thread(blackbox.flush, 3.0)`; reset takes the lock, 204 or 404; `RequestValidationError` handler returning the Error_Body with a fixed message, no input values and Forbidden_Key segments as `"<redacted>"`; fixed messages per `DemoError` code; docs and OpenAPI URLs disabled
    - _Requirements: 16.2, 16.3, 16.4, 16.5, 16.7, 16.8, 16.9, 16.10, 16.11, 17.3, 18.1, 18.2, 18.3, 23.1, 23.2_
  - [x] 3.7 Write demo endpoint unit tests
    - `tests/unit/test_demo.py`: 422 for extra field, wrong enum and missing field with no value echoed; extra field `password` → `field: "<redacted>"`; concurrent trigger → 429 and the user count unchanged (checkout held on an `asyncio.Event`); reset of the seeded user → 404 and nothing deleted; reset of a Demo_User → 204; two triggers use different Demo_Users and neither changes the other's balance; demo control requests produce no SDK events (only the inner `/checkout` does); override cleared after a checkout that raises; success with the global toggle enabled still returns 200
    - _Requirements: 16.2, 16.3, 16.5, 16.11, 17.3, 17.5, 18.1, 18.2, 22.4, 23.1, 23.2_
  - [x] 3.8 Write property test for override scope (CP-10)
    - `tests/property/test_override_scope.py`: `prop_override_scoped` generates request specs (`override ∈ {True, False, None}`, variant) and a global toggle value, runs them with `asyncio.gather` through one `ASGITransport` client on a fresh SQLite file; each request fails iff override is `True`, or `None` with the toggle on; the toggle is unchanged afterwards
    - **Property 10: CP-10 Failure Override Scope**
    - _Requirements: 16.5, 17.1, 17.2, 17.3, 17.4, 17.5_
  - [x] 3.9 Write demo outcome integration test (CP-9)
    - `tests/integration/test_demo_trigger.py::test_demo_outcomes[scenario-variant]` × 5 repeats: SDK initialised with `start_sender=False`, trigger through the composed app, queue drained and posted to the real Collector; responses match failure/buggy 500/500000→350000/0, failure/fixed 500/500000/0, success 200/350000/1; seeded user unchanged; exactly one new Trace with one `request_end`; a reset afterwards leaves platform rows unchanged
    - **Property 9: CP-9 Demo Balance Outcomes**
    - _Requirements: 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.10, 18.3, 22.4_

- [x] 4. Checkpoint - Phase 1
  - Ensure all tests pass, ask the user if questions arise.

### Phase 2 — Dashboard

- [x] 5. Dashboard scaffold
  - [x] 5.1 Create the Next.js project and tooling
    - `apps/dashboard/`: `package.json` with exact versions (current stable `next`, `react`, `react-dom`, `lucide-react`, `server-only`, `@fontsource-variable/jetbrains-mono`, `@fontsource/ibm-plex-sans`; dev `typescript`, `tailwindcss`, `@tailwindcss/postcss`, `vitest`, `fast-check`, `@playwright/test`, `@types/node`, `@types/react`, `eslint`, `eslint-config-next`), `"engines": {"node": ">=24"}`, committed `package-lock.json`; `tsconfig.json` with `strict: true`; `next.config.ts` with `output: "standalone"`; `postcss.config.mjs`; ESLint config extending Next with `react/no-danger` as error; `vitest.config.ts` (excludes `e2e/`)
    - Root `pyproject.toml`: ruff `extend-exclude` adds `apps/dashboard` and `node_modules`; `.gitignore` adds `.next/`, `apps/dashboard/test-results/`, `apps/dashboard/playwright-report/`
    - `.github/workflows/ci.yml`: new `dashboard` job on Node 24 running `npm ci`, `npx tsc --noEmit`, `npx eslint .`, `npx vitest run` and `npm run build` with no `DASHBOARD_*` variables, in `apps/dashboard`
    - _Requirements: 9.6, 9.11, 15.7, 20.8, 21.1, 22.5_
  - [x] 5.2 Implement the server-only env, guard and API client
    - `lib/env.ts` (`import "server-only"`, reads `DASHBOARD_MODE` and the five other `DASHBOARD_*` variables only when called, validates mode and the `bbr_` prefix, no `NEXT_PUBLIC_` names); `lib/types.ts` mirroring the Pydantic models plus `ErrorBody`, `Result<T>`, `FieldDiff`, `TracePoll`; `lib/api.ts` (`import "server-only"`) with `api.{overview, incidents, incident, traces, trace, events, state}` and `demo.{trigger, reset}`, bearer header, `cache: "no-store"`, 5 s `AbortSignal.timeout`, 204 returned without body parsing, `pickError` forwarding only `code`/`message`/`details`, 502 `upstream_unavailable` on network error or timeout
    - `lib/guard.ts`: `guard()` as in the design (config check → 503 `dashboard_misconfigured`; `private` → ok; `public-demo` → `overview().project.is_demo` check cached per process, cleared on failure and on any upstream 401)
    - No module reads `process.env` at top level
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.6, 9.7, 9.8, 9.9, 9.10, 9.11, 9.12_
  - [x] 5.3 Write API client and guard tests
    - `lib/api.test.ts` with a mocked `fetch`: bearer header sent, 204 returns ok without calling `json()`, upstream error reduced to `code`/`message`/`details` with no extra fields, timeout and network error → 502 `upstream_unavailable`
    - `lib/guard.test.ts`: public-demo with `is_demo: false` → Misconfigured_Response; with `is_demo: true` → ok and a second call makes no fetch; after an upstream failure the next call re-verifies; a 401 clears the cache; key without `bbr_` or unknown mode → 503 naming the variable and no fetch; private → ok without fetching overview
    - _Requirements: 9.2, 9.4, 9.5, 9.7, 9.8, 9.9, 9.10, 9.12, 22.5, 22.10_
  - [x] 5.4 Add design tokens, fonts, AppShell and shared states
    - `app/globals.css` with the `@theme` tokens (including the font fallback stacks) and reduced-motion rule from the design; `app/layout.tsx` imports `@fontsource/ibm-plex-sans` (400/500/600) and `@fontsource-variable/jetbrains-mono`; `AppShell` with skip link, nav and SVG brand mark; shared `StatusBadge` (color + icon + text label), `EmptyState`, `ErrorState` (client, retry; also renders `dashboard_misconfigured` with its fixed message and no telemetry), `Skeleton` (text label, `motion-safe:animate-pulse`), `NotFound`; `app/error.tsx`, `app/not-found.tsx`; `lib/format.ts`, `lib/anomalies.ts` with the exact Req 12.7 strings; every page and route exports `dynamic = "force-dynamic"` and calls `guard()` first
    - _Requirements: 9.8, 9.11, 12.7, 14.1, 14.2, 14.3, 14.4, 15.1, 15.2, 15.3, 15.4, 15.5, 15.7_
  - [x] 5.5 Write token and helper tests
    - `lib/anomalies.test.ts` (five texts exact, unknown code handled), `lib/format.test.ts` (`formatRupiah`, `formatUtc`, `shortId`, `statusClass`), `lib/contrast.test.ts` parsing `globals.css` and asserting every ratio in the design's contrast tables against 4.5:1 / 3:1
    - _Requirements: 12.7, 15.1, 22.5_

- [x] 6. Dashboard pages
  - [x] 6.1 Implement `lib/diff.ts` and `lib/rewind.ts`
    - `jsonEqual` (key-order independent), `fieldDiff(pre, post)` sorted by field; `snapshotsFromEvents` (state_snapshot rows of the events list with their Step, non-object `pre`/`post` as `{}`), `clampStep`, `stepForKey`, `stateAtStep`, `parseStep` (missing/non-integer/`NaN` → last Step, clamp out-of-range, `n = 0` → `null`)
    - _Requirements: 8.1, 8.2, 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14_
  - [x] 6.2 Write property test for field diff (CP-7)
    - `lib/diff.test.ts`: `prop_field_diff` with fast-check (`numRuns: 200`) over arbitrary JSON objects
    - **Property 7: CP-7 Field Diff Correctness**
    - _Requirements: 8.1, 12.6, 22.5_
  - [x] 6.3 Write property test for rewind state (CP-8)
    - `lib/rewind.test.ts`: `prop_state_at_step` over event lists of length 0..50 with arbitrary types, initial step inputs (missing, in/out of range, negative, fractional, `NaN`, arbitrary strings) and navigation action sequences; `n = 0` gives `null` and no state; snapshots come only from the same list
    - **Property 8: CP-8 Rewind State**
    - _Requirements: 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14, 22.5_
  - [x] 6.4 Build the incident detail page
    - `app/incidents/[id]/page.tsx` fetching the incident first, then events by `incident.trace_id` (no `/state` call); `IncidentHeader`, `CompletenessBanner` (anomaly texts, out-of-order note, truncation note), `TraceExplorer` client component computing snapshots from the events, with `RewindControls` (labelled icon buttons + range scrubber with `aria-valuetext`, all disabled with zero events), `Timeline` (step buttons, `aria-current="step"`, ←/→/Home/End), `EventInspector` (every field, payload in `<pre>` as text), `StateDiff` (Field_Diffs, `missing_fields`, "No state captured yet at this step"); "No events recorded for this trace" empty state; `?step=` parsed with `parseStep` and updated via `history.replaceState`; `loading.tsx`; 404 → `notFound()`, 502 → "API unreachable" with retry, other errors → ErrorState with code; panes stack below `lg`
    - _Requirements: 5.1, 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9, 12.10, 12.11, 12.12, 12.13, 12.14, 14.1, 14.2, 14.3, 14.4, 15.4, 15.6, 21.1, 21.2_
  - [x] 6.5 Build the trace detail page
    - `app/traces/[id]/page.tsx`: `api.trace(id)` and `api.events(id)` in parallel, `IncidentHeader` in trace mode, `CompletenessBanner` and `TraceExplorer`, with a link to the incident when `incident_id` is set; loading/not-found/unreachable/error states
    - _Requirements: 13.2, 13.3, 14.1, 14.2, 14.3, 14.4_
  - [x] 6.6 Build the basic incidents list page
    - `app/incidents/page.tsx`: `IncidentTable` (trigger, method, route, HTTP status, completeness, opened time, short trace id; card list below `md`), `Pager` ("Next page" with `cursor=<next_cursor>` in the URL, "First page"), empty state, loading/unreachable/error states. Filter controls come in task 13.7
    - _Requirements: 11.1, 11.4, 14.1, 14.2, 14.4, 15.2, 15.6_
  - [x] 6.7 Build the overview page
    - `app/page.tsx`: project name, `MetricTile`s for every Req 3 value, incidents by trigger, 5 most recent incidents (`IncidentTable` compact), link to `/demo`, empty state when `events_total` is 0 explaining the SDK and the demo; loading/unreachable/error states
    - _Requirements: 10.1, 10.2, 14.1, 14.2, 14.4_

- [x] 7. Demo UI and BFF routes
  - [x] 7.1 Implement the limiter, the capped body reader and the poller
    - `lib/ratelimit.ts`: `createLimiter({limit, windowMs, maxKeys: 10_000})` with per-access expiry, full sweep when the map is full, `"overflow"` bucket if still full, `Retry-After` seconds; `demoLimiter` (`DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR`, default 20, 1 h) and `pollLimiter` (120/min); `clientKey(headers, trustProxy)` (rightmost `X-Forwarded-For` only when trusted, else `"shared"`), with the `shortcut:` comment from Req 19.4
    - `lib/body.ts`: `readCappedJson(req, 1024)` rejecting on `Content-Length` before reading, then counting streamed bytes and cancelling past the cap → 413 `payload_too_large`
    - `lib/poll.ts`: `isTraceReady` and `pollTrace` as in the design (no request for null `trace_id`, deadline from the first poll, `AbortSignal.timeout(remaining)` per request, no request after the deadline, `timeout` carries the latest summary)
    - _Requirements: 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9, 19.10, 19.11_
  - [x] 7.2 Write limiter and body-reader tests
    - `lib/ratelimit.test.ts` with an injected clock: 21st request in an hour refused with `Retry-After`, window reopens; filling 10,000 keys then adding one sweeps expired keys; with none expired the new key lands in `"overflow"`; map size never exceeds the cap + 1; `clientKey` ignores XFF when untrusted and takes the rightmost entry only when trusted
    - `lib/body.test.ts`: declared `Content-Length` 1025 → 413 without reading; a stream without `Content-Length` that exceeds 1 KiB → 413 and the stream is cancelled; 1024 bytes accepted
    - _Requirements: 19.3, 19.4, 19.9, 19.10, 22.5_
  - [x] 7.3 Write property test for honest polling (CP-12)
    - `lib/poll.test.ts`: `prop_poll_honest` over generated scenarios, `trace_id` (including `null`), poll-result sequences (not found, partial, complete without incident, incident on incomplete trace, ready, upstream error) and per-request latencies on a fake clock; asserts no request for null, every start before the deadline with timeout ≤ remaining, starts ≥ `intervalMs` apart, `ready` only after a Trace_Ready summary with the right href, else `timeout` with the last received summary
    - **Property 12: CP-12 Honest Demo Result**
    - _Requirements: 3.3, 19.5, 19.6, 19.7, 19.8_
  - [x] 7.4 Implement the BFF route handlers
    - `app/api/demo/trigger/route.ts`, `app/api/demo/reset/route.ts`: in order, `guard()` → 503, `content-type: application/json` else 415 (CSRF guard), rate limit → 429 before any upstream call, `readCappedJson` → 413, exact allowlist → 422 without values (Forbidden_Key names as `"<redacted>"`; reset forwards only the validated UUID), upstream via `demo.*` with 5 s timeout → 502 `upstream_unavailable`, upstream errors forwarded as `code`/`message`/`details` only, success returns the six result fields or 204; fixed message per error code
    - `app/api/traces/[id]/route.ts`: `guard()`, UUID check → 422, `pollLimiter` → 429, then exactly `{id, status, completeness, anomalies, incident_id}` or the forwarded error
    - `lib/bff.ts`: browser client `triggerDemo`, `resetDemo`, `getTrace(id, {timeoutMs})` (no keys)
    - _Requirements: 9.3, 9.4, 9.5, 9.6, 9.8, 19.2, 19.3, 19.4, 19.9, 19.11, 23.1, 23.2_
  - [x] 7.5 Write BFF route tests
    - `app/api/**/route.test.ts` with mocked `lib/api.ts`: 503 when the guard fails; 415 on wrong content type; 413 by Content-Length and by streamed size; 422 for extra field/wrong enum with no value echoed and `api_key` reported as `"<redacted>"`; reset with a non-UUID → 422 and no upstream call; 429 + `Retry-After` without an upstream call; 502 on upstream timeout; forwarded error has only `code`/`message`/`details`; success body has exactly the allowlisted fields and no key string; poll route returns exactly five fields and 429 after 120 requests in a minute
    - _Requirements: 9.3, 9.4, 9.5, 9.8, 19.2, 19.3, 19.9, 19.11, 22.5, 22.10, 23.1, 23.2_
  - [x] 7.6 Build the demo page
    - `app/demo/page.tsx` with `DemoPanel` client component: scenario and variant radio groups, trigger button, result card (HTTP status, balance before/after in Rupiah, order count; `fixed` labelled "Corrected code path: balance after failure", no "verified"/"fixed" verdict wording), `pollTrace` with `router.push` on `ready`, "Still processing" with trace id, latest completeness, anomaly texts, incident yes/no, trace link and "Check again" on `timeout`, error with retry on `no_trace_id`, "Reset this demo user", `aria-live="polite"` status region, rate-limit and error messages
    - _Requirements: 19.1, 19.5, 19.6, 19.7, 19.8, 19.12, 14.2, 14.4_

- [x] 8. Checkpoint - Phase 2
  - Ensure all tests pass, ask the user if questions arise.

### Phase 3 — Integration, E2E, security, regression

- [x] 9. Compose, configuration and docs
  - [x] 9.1 Add the dashboard image and Compose wiring
    - `apps/dashboard/Dockerfile`: two `node:24-alpine` stages, `npm ci`, `npm run build` with no secret `ARG`/`ENV`, standalone output, `USER node`, port 3000; `apps/dashboard/.dockerignore` excluding `.env*`, `node_modules`, `.next`, `e2e` results
    - `docker-compose.yml`: `dashboard` on 3000 with `internal` + `public`, `DASHBOARD_MODE=public-demo` and the `DASHBOARD_*` variables; `checkout-demo` on `internal` only with no published port and `CHECKOUT_DEMO_ENABLED: "true"`; `api` gets `BLACKBOX_BOOTSTRAP_PROJECT_NAME=blackbox-demo`, `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO="true"` and `BLACKBOX_BOOTSTRAP_READ_KEY`; no Docker socket anywhere; header comment lists the four services
    - `.env.example`: `BLACKBOX_BOOTSTRAP_READ_KEY`, `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=false`, `DASHBOARD_MODE=public-demo`, `DASHBOARD_API_URL`, `DASHBOARD_API_READ_KEY`, `DASHBOARD_DEMO_URL`, `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR=20`, `DASHBOARD_TRUST_PROXY=false`, `CHECKOUT_DEMO_ENABLED=false` with placeholder values
    - Confirm `security.md` states the 20/hour per-client-IP limit and the isolated synthetic Demo_User; edit only if it has drifted
    - _Requirements: 9.1, 9.11, 20.1, 20.2, 20.3, 20.4, 20.5, 20.6, 20.8_
  - [x] 9.2 Write the Compose test
    - `tests/unit/test_compose.py`: parse `docker compose config --format json` (skip with a reason when the Docker CLI is absent); assert dashboard port, networks and `DASHBOARD_MODE=public-demo`; checkout-demo internal-only with no ports and `CHECKOUT_DEMO_ENABLED=true`; api `BLACKBOX_BOOTSTRAP_PROJECT_NAME=blackbox-demo` and `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true`; no `docker.sock` in any volume; `.env.example` lists every Req 20.3 variable
    - _Requirements: 20.1, 20.2, 20.3, 20.5, 20.6_
  - [x] 9.3 Update README and Kiro usage log
    - `README.md`: dashboard section, one-command local setup including `python -m api.keys new-read`, env var table with the new variables, both Dashboard_Modes with the statement that `private` mode must be deployed behind reverse-proxy authentication or Coolify basic auth because the dashboard has no user auth, the note that the `fixed` demo variant is not fix verification, running Vitest and Playwright
    - `docs/kiro-usage.md`: entries for the incident-explorer requirements, design, tasks and this revision session (prompt, decision, artifact, outcome)
    - _Requirements: 9.9, 20.3, 20.7_

- [x] 10. Playwright E2E against the Compose stack
  - [x] 10.1 Configure Playwright and write the demo-flow specs
    - `apps/dashboard/playwright.config.ts` with `testDir: "./e2e"` and `baseURL` from env (default `http://localhost:3000`); `npm run e2e` script
    - `apps/dashboard/e2e/demo-flow.spec.ts`: failure/buggy → incident page shows "HTTP 5xx", "Complete", balance 500,000 → 350,000; failure/fixed → incident page shows 500,000 → 500,000; success → trace page with no incident link; demo page text contains no "verified"/"fixed" verdict wording
    - _Requirements: 16.8, 16.9, 16.10, 19.6, 19.12, 22.6_
  - [x] 10.2 Write the no-key-in-browser spec (CP-11)
    - `apps/dashboard/e2e/no-keys.spec.ts`: visit every page and call every BFF route; capture all responses (HTML, JS, CSS, JSON); none contains the configured Read_Key or Ingestion_Key or matches `bb[kr]_[A-Za-z0-9_-]{20,}`
    - **Property 11: CP-11 No Key Reaches the Browser**
    - _Requirements: 9.1, 9.2, 9.3, 22.7_
  - [x] 10.3 Write the escaping spec
    - `apps/dashboard/e2e/escaping.spec.ts`: ingest an event whose operation and payload values are `<img src=x onerror=alert(1)>` and a URL; the trace page shows them as text, no dialog fires, no `<img>` or `<a>` is created from them
    - _Requirements: 12.5, 21.1, 21.2_
  - [x] 10.4 Write keyboard and 375 px specs
    - `apps/dashboard/e2e/a11y.spec.ts`: Tab reaches every control with a visible focus outline; inside the timeline ←/→/Home/End change the selected Step and the `step` URL parameter; reload restores the Step; `?step=abc` selects the last Step; with `reducedMotion: "reduce"` computed `transition-duration` is `0s`; at 375 px the panes stack and `scrollWidth <= clientWidth`
    - _Requirements: 12.4, 12.10, 12.14, 15.3, 15.5, 15.6_

- [x] 11. Security and regression
  - [x] 11.1 Write read-error safety tests
    - `tests/security/test_read_errors.py`: 422 per class on the implemented endpoints (unknown param, `limit` 0/101/"x", non-base64 cursor, wrong JSON shape, naive datetime in the cursor, bad UUID); a planted `SEEDED-SECRET-<n>` in any parameter never appears in the body; unknown query parameter `token` → `field: "<redacted>"`; logs captured during the run contain neither keys nor hashes
    - _Requirements: 1.11, 2.2, 2.8, 22.1, 22.9_
  - [x] 11.2 Run the full regression and static checks
    - Full `pytest` (capture-and-ingestion tests unmodified + new), `ruff check`, `ruff format --check`, `mypy --strict` (API, SDK); dashboard `tsc --noEmit`, `eslint`, `vitest run`, `npm run build` with no `DASHBOARD_*` variables; Playwright specs of task 10 against `docker compose up`
    - _Requirements: 20.8, 22.8_

- [x] 12. Checkpoint - Phase 3
  - Ensure all tests pass, ask the user if questions arise.

### Phase 4 — Optional extensions (deferrable)

- [ ] 13. Filters, search, trace list and polish
  - [ ]* 13.1 Add incident list filters and `q` search
    - `GET /incidents` gains `trigger`, `completeness`, `since` (inclusive), `until` (exclusive) and `q` (trace-id prefix / route contains / any operation contains, case-insensitive, `_like_escape` with `ESCAPE '\'`), each appended only when present; `since >= until` → `ApiError(422)` with `field: "since"`, `reason: "since_not_before_until"`
    - _Requirements: 2.6, 4.3, 4.4, 4.5, 4.6, 4.7_
  - [ ]* 13.2 Write filter and filter-error tests
    - `tests/integration/test_reads.py`: each filter alone and combined; `q` matches trace-id prefix, route and operation case-insensitively; `%`/`_` matched literally
    - `tests/security/test_read_errors.py`: `since == until`, naive `since`, `q` of spaces, 129-char `q` → 422 without the value
    - _Requirements: 2.2, 2.6, 4.3, 4.4, 4.5, 4.6, 4.7, 22.1_
  - [ ]* 13.3 Write property test for filter semantics (CP-4)
    - `tests/property/test_incident_filters.py`: `prop_filter_model` compares the returned id set with a Python reference model for `trigger`, `completeness`, `since`, `until`, `q` (with `%`, `_`, `\`, mixed case, surrounding spaces)
    - **Property 4: CP-4 Filter Semantics**
    - _Requirements: 2.6, 4.3, 4.4, 4.5, 4.6, 4.7_
  - [ ]* 13.4 Implement and test the trace list API
    - `GET /traces` with `_summary_select`, `completeness`, `status_class` (`2xx`–`5xx` ranges, `none` = null status), `has_incident`, keyset on `(last_received_at, id)`; integration tests for each filter; `/traces` added to the endpoint list of tasks 2.10 and 2.11
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 22.1, 22.2_
  - [ ]* 13.5 Write property test for pagination (CP-3)
    - `tests/property/test_read_pagination.py`: `prop_pagination_exact` generates rows with tied `opened_at`/`last_received_at`, random filters and `limit` 1..100 for incidents and traces; following cursors returns each row once, in order, equal to one unpaginated SQL query
    - **Property 3: CP-3 Pagination Exactness**
    - _Requirements: 2.3, 2.4, 2.5, 4.1, 6.1, 6.2, 6.3, 6.4_
  - [ ]* 13.6 Implement and test URL filter state
    - `lib/query.ts`: `parseIncidentFilters`, `parseTraceFilters`, `toApiParams`, `toHref`; drops empty and unknown keys; `datetime-local` (UTC) → `YYYY-MM-DDTHH:mm:00Z`; `lib/query.test.ts`: fast-check round trip `parseIncidentFilters(toHref(f)) == f` and the same for trace filters; datetime examples
    - _Requirements: 11.2, 11.3, 13.1, 22.5_
  - [ ]* 13.7 Add the incidents FilterBar
    - `FilterBar` (`<form method="get">` for `q`, `trigger`, `completeness`, `since`, `until`) on `/incidents`; pager links keep the filters; empty state naming the active filters with a clear link
    - _Requirements: 11.2, 11.3, 11.5_
  - [ ]* 13.8 Build the trace list page
    - `app/traces/page.tsx` (filters of Req 6, URL-synced, `TraceTable`, `Pager`, empty state, loading/unreachable/error states); nav entry "Traces"
    - _Requirements: 13.1, 14.1, 14.2, 14.4_
  - [ ]* 13.9 Write layout and render-time specs
    - `apps/dashboard/e2e/a11y.spec.ts`: no horizontal page scroll at 768, 1024 and 1440 px on every page; `apps/dashboard/e2e/perf.spec.ts`: 20 sequential requests to the seeded demo incident page, p95 time to the document response < 2 s
    - _Requirements: 15.6, 15.8_
  - [ ]* 13.10 Apply the design-system polish
    - Review every page against design.md: tokens only (no inline `style`), status color always beside a text label and icon, `aria-label` on icon-only controls, `aria-hidden` on decorative icons, focus ring on every interactive element, `transition-colors duration-150` only on state changes, tab order equal to visual order; `lib/contrast.test.ts` still passes after any token change; no new features
    - _Requirements: 15.1, 15.2, 15.3, 15.4, 15.5, 15.7_

- [x] 14. Final checkpoint
  - Ensure all tests pass, ask the user if questions arise.
  - Python: `ruff check`, `ruff format --check`, `mypy --strict`, full `pytest` (capture-and-ingestion + new); dashboard: `tsc --noEmit`, `eslint`, `vitest run`, `npm run build`, Playwright against `docker compose up`
  - _Requirements: 22.8_

## Notes

- Phases 1–3 are required. **Phase 4 (task 13, all `*` sub-tasks) is explicitly deferrable**: cut it first if any P0 gate is at risk. Deferring it leaves these criteria unimplemented: 2.6, 4.3–4.7, 6.1–6.4, 11.2, 11.3, 11.5, 13.1, 15.8, CP-3 and CP-4; the 768/1024/1440 layout checks of 15.6 and the polish of 13.10 also wait. Until task 13.1 lands, filter parameters on `/incidents` return 422 as unknown parameters, which is consistent with Req 2.2.
- Tests sit in the sub-task right after the code they cover.
- Property tests use the existing Hypothesis profiles (`ci` 200, `dev` 50) and fast-check `numRuns: 200`; each carries `# Feature: incident-explorer, Property N: <title>` (or `//` in TypeScript).
- The capture-and-ingestion SDK, Collector and tests are not edited; `failure.py` and `app.py` keep their public interface so `tests/unit/test_checkout_*.py` pass unchanged. The Forbidden_Key field redaction leaves the existing `project_id` and `user_email` expectations unchanged.
- Migration `0001` is never edited; `0002_read_keys` is new.
- Node.js 24 LTS (`node:24-alpine`) everywhere. Fonts come from `@fontsource` packages, so `next build` needs no network beyond `npm ci` and no secrets.
- Playwright lives entirely in `apps/dashboard/` (`e2e/`, `playwright.config.ts`) so `@playwright/test` resolves from that package. It runs pre-release against Compose, not on every push.
- The dashboard has no user auth: `public-demo` mode serves only an `is_demo` project; `private` mode must sit behind external access control.
- The `fixed` demo variant is not fix verification; VERIFIED proof belongs to replay-and-verification.
- PyYAML is not installed, so task 9.2 reads Compose through `docker compose config --format json` instead of adding a dependency.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "2.1"] },
    { "id": 2, "tasks": ["1.4", "1.5"] },
    { "id": 3, "tasks": ["1.6", "2.2"] },
    { "id": 4, "tasks": ["2.3", "2.6", "2.8"] },
    { "id": 5, "tasks": ["2.4", "2.5", "2.7", "2.9"] },
    { "id": 6, "tasks": ["2.10", "2.11"] },
    { "id": 7, "tasks": ["3.1", "3.4"] },
    { "id": 8, "tasks": ["3.2", "3.5"] },
    { "id": 9, "tasks": ["3.3", "3.6"] },
    { "id": 10, "tasks": ["3.7", "3.8", "3.9"] },
    { "id": 11, "tasks": ["4"] },
    { "id": 12, "tasks": ["5.1"] },
    { "id": 13, "tasks": ["5.2", "5.4", "6.1", "7.1"] },
    { "id": 14, "tasks": ["5.3", "5.5", "6.2", "6.3", "7.2", "7.3"] },
    { "id": 15, "tasks": ["6.4", "6.5", "6.6", "6.7", "7.4"] },
    { "id": 16, "tasks": ["7.5", "7.6"] },
    { "id": 17, "tasks": ["8"] },
    { "id": 18, "tasks": ["9.1", "11.1"] },
    { "id": 19, "tasks": ["9.2", "9.3", "10.1"] },
    { "id": 20, "tasks": ["10.2", "10.3", "10.4"] },
    { "id": 21, "tasks": ["11.2"] },
    { "id": 22, "tasks": ["12"] },
    { "id": 23, "tasks": ["13.1", "13.4", "13.6", "13.10"] },
    { "id": 24, "tasks": ["13.2", "13.3", "13.5", "13.7", "13.8"] },
    { "id": 25, "tasks": ["13.9"] },
    { "id": 26, "tasks": ["14"] }
  ]
}
```
