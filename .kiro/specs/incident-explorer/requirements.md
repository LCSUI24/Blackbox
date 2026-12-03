# Requirements Document

## Introduction

This document specifies the **incident-explorer** feature of BlackBox (PRD FR-05, FR-10, FR-11, §3 steps 2–3, §5, §7). It builds on the implemented capture-and-ingestion feature (`projects`, `traces`, `events`, `incidents` tables with composite `project_id` keys; bearer ingestion key looked up by SHA-256; `get_timeline` ordering; checkout demo with `SAFE_FIELDS = {"checkout": {"balance": "int", "order_count": "int"}}`).

The feature adds:

1. Project-scoped, read-only REST endpoints under `/api/v1`, authorized by a separate per-project Read_Key.
2. A Next.js developer dashboard in `apps/dashboard/` that calls the API only from its server (backend-for-frontend); the browser never receives any key.
3. An interactive synthetic checkout demo on the checkout-demo service that produces real traces through the real SDK, Collector and incident detection.
4. Tests proving the full chain: failed checkout → SDK → Collector → PostgreSQL → incident → dashboard.

Out of scope: AI analysis, test generation, replay, verification, dependency graph, export, multi-tenant workspaces, user accounts, and all P1/P2 items. The capture-and-ingestion spec is not modified; its behavior and tests stay as they are.

Deployment modes: the Dashboard has no user authentication. In the default `public-demo` mode it serves only a project flagged `is_demo`, which holds synthetic demo data. In `private` mode it serves any project's data and must be deployed behind external access control (reverse-proxy authentication or Coolify basic auth); the application itself does not implement user auth.

Clarification on the `fixed` variant: triggering the demo with `variant = fixed` only demonstrates that the corrected code path leaves the balance unchanged. It is not fix verification. Regression-test-based VERIFIED proof belongs to the later replay-and-verification spec, and this feature shows no "verified" or "fixed" verdict.

---

## Glossary

- **API**: The FastAPI service in `services/api/`.
- **Read_API**: The read-only `GET` endpoints under `/api/v1` defined in Requirements 2–8.
- **Collector**: `POST /api/v1/events/batch`, as defined by capture-and-ingestion.
- **Ingestion_Key**: The existing `bbk_` Project_Key; stored as `projects.key_hash`.
- **Read_Key**: A per-project bearer token with prefix `bbr_` and 256 bits of randomness; stored only as `projects.read_key_hash` (SHA-256 hex).
- **Authenticated_Project**: The Project whose `read_key_hash` equals the SHA-256 hash of the presented Read_Key.
- **Error_Body**: `{"error": {"code", "message", "details": [{"event_index", "field", "reason"}]}}`; for query parameters `event_index` is `null` and `field` is the parameter name. Never contains input values.
- **Clock**: The API's injectable time source.
- **Timeline_Order**: `sequence ASC, received_at ASC, event_id ASC`, the order returned by `get_timeline`.
- **Cursor**: An opaque string returned by a list endpoint that encodes the sort key of the last returned row.
- **Page**: One response of a list endpoint: `{"items": [...], "next_cursor": <string|null>}`.
- **Request_End**: The `request_end` Event of a Trace with the highest `(sequence, event_id)`, if any. This is the same Event ingestion uses for `traces.status` and `traces.ended_at`.
- **Route**: `safe_payload.route` of the Request_End (a route template, never a resolved path).
- **Status_Class**: `2xx`, `3xx`, `4xx`, `5xx` from `traces.status`, or `none` when `traces.status` is null.
- **Snapshot**: A `state_snapshot` Event whose `safe_payload` has the form `{"pre": {...}, "post": {...}}`.
- **Field_Diff**: For one Snapshot and one top-level field name in the union of `pre` and `post` keys: `{field, pre, post, change}` where `change` is `unchanged`, `changed`, `added` (only in `post`) or `removed` (only in `pre`), compared by JSON value equality.
- **Step**: A zero-based index into a Trace's events in Timeline_Order. A Trace with zero events has no Steps.
- **State_At_Step**: The Snapshot with the highest Step less than or equal to the selected Step, or none if no such Snapshot exists or the Trace has no Steps.
- **Forbidden_Key**: A key name for which `blackbox.redaction.is_forbidden` returns true (the shared redaction rule in `security.md`).
- **Demo_Project**: A Project whose `projects.is_demo` column is true.
- **Dashboard_Mode**: The value of `DASHBOARD_MODE`: `public-demo` (default) or `private`.
- **Misconfigured_Response**: HTTP 503 with an Error_Body of code `dashboard_misconfigured` and the fixed message "dashboard misconfigured: public mode requires a demo project".
- **Trace_Ready**: For the `failure` scenario, a trace summary with non-null `status`, `completeness = complete` and non-null `incident_id`; for the `success` scenario, a trace summary with non-null `status` and `completeness = complete`.
- **Poll_Deadline**: The instant 10 s after the first poll request of a Demo_Trigger starts, measured on the Browser's monotonic clock and including network time.
- **Dashboard**: The Next.js App Router application in `apps/dashboard/` (TypeScript strict, Tailwind).
- **BFF**: The Dashboard's server components and route handlers (under `apps/dashboard/app/api/`) that call the API and the Demo_Service.
- **Browser**: Any client receiving Dashboard HTML, JavaScript bundles or BFF responses.
- **Demo_Service**: The checkout-demo service (`examples/checkout-demo/`) instrumented with the SDK.
- **Checkout_Demo**, **Deterministic_Failure**, **fail_order_insert**: As defined in the capture-and-ingestion spec.
- **Demo_Trigger**: `POST /demo/trigger` on the Demo_Service.
- **Demo_Reset**: `POST /demo/reset` on the Demo_Service.
- **Demo_User**: A synthetic user created by one Demo_Trigger with a new UUID and balance Rp 500,000. The seeded user `00000000-0000-0000-0000-000000000001` is never a Demo_User.
- **Request_Failure_Override**: A per-request, tri-state context variable (`ContextVar[bool | None]`) in `examples/checkout-demo/failure.py`: `True` forces the order INSERT to fail, `False` forces it to succeed even when the global toggle is on, and `None` (default) follows the global `fail_order_insert` toggle.
- **Anomaly**: `missing_start`, `missing_end`, `sequence_gap`, `duplicate_sequence` or `missing_parent`, as stored on `traces.anomalies`.

---

## Requirements

### Area A — Read authorization

### Requirement 1: Read Key

**User Story:** As a platform operator, I want a read key separate from the ingestion key, so that a leaked SDK key cannot read telemetry and the dashboard key cannot write it.

#### Acceptance Criteria

1. THE API SHALL provide Alembic migration `0002` that adds a nullable, unique `projects.read_key_hash` text column and a `projects.is_demo` boolean column (not null, default false) without editing migration `0001`.
2. WHEN the API starts with `BLACKBOX_BOOTSTRAP_READ_KEY` set, THE API SHALL store the SHA-256 hex of the value as `read_key_hash` on the bootstrap Project, so that repeated starts leave one Project row with that hash.
3. IF `BLACKBOX_BOOTSTRAP_READ_KEY` is set without the `bbr_` prefix, equal to `BLACKBOX_BOOTSTRAP_PROJECT_KEY`, or without `BLACKBOX_BOOTSTRAP_PROJECT_KEY` set, THEN THE API SHALL refuse to start and log the variable name without its value.
4. THE API's local key command SHALL generate a Read_Key with prefix `bbr_` and 256 bits from a cryptographically secure source and print the key once.
5. WHEN a Read_API request arrives, THE API SHALL hash the bearer token with SHA-256, look up the Project by the indexed `read_key_hash`, and compare hashes in constant time.
6. IF a Read_API request has no bearer token, an unknown token, or an Ingestion_Key, THEN THE API SHALL return HTTP 401 with an Error_Body.
7. IF a Collector request carries a Read_Key, THEN THE Collector SHALL return HTTP 401 and persist no events.
8. THE API SHALL filter every Read_API query by the Authenticated_Project's `id`.
9. IF a Read_API path identifier (incident id or trace id) belongs to another Project or does not exist, THEN THE API SHALL return HTTP 404 with the same Error_Body for both cases.
10. THE API SHALL send no CORS headers on any endpoint.
11. THE API SHALL log neither Read_Keys nor their hashes.
12. WHEN the API starts with a bootstrap Project configured, THE API SHALL set `is_demo` on that Project to true if `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true` and to false otherwise.
13. IF `BLACKBOX_BOOTSTRAP_PROJECT_KEY` is set without the `bbk_` prefix, THEN THE API SHALL refuse to start (existing capture-and-ingestion behavior, kept unchanged).

### Area B — Read API

### Requirement 2: Common Read API Behavior

**User Story:** As a dashboard developer, I want every read endpoint to behave the same way on errors and pagination, so that the client logic stays small.

#### Acceptance Criteria

1. THE Read_API SHALL serve only `GET` requests and return JSON.
2. IF a query parameter is unknown, malformed, out of range, or a Cursor fails to decode, THEN THE Read_API SHALL return HTTP 422 with an Error_Body naming the parameter and a reason code, without the parameter value.
3. THE Read_API SHALL accept `limit` as an integer from 1 to 100 with default 25 on every list endpoint.
4. WHEN a list endpoint has more matching rows after the returned Page, THE Read_API SHALL return a non-null `next_cursor`; otherwise `next_cursor` SHALL be `null`.
5. WHEN a request repeats the same filters with the returned `next_cursor`, THE Read_API SHALL return the rows that follow the last returned row in the endpoint's sort order (keyset pagination).
6. THE Read_API SHALL accept `since` and `until` as UTC ISO-8601 datetimes where defined, with `since` inclusive and `until` exclusive; IF `since` is not earlier than `until`, THEN THE Read_API SHALL return HTTP 422.
7. THE Read_API SHALL return all timestamps as UTC ISO-8601 strings and all ids as lowercase UUID strings.
8. IF a validation error names a field path segment that is a Forbidden_Key, THEN THE API SHALL report that segment as `"<redacted>"` in the Error_Body `field`, for request bodies, query parameters and path parameters alike; segments that are not Forbidden_Keys (for example `project_id`, `user_email`) SHALL be reported unchanged.

### Requirement 3: Overview Metrics

**User Story:** As a developer, I want headline numbers computed from stored data, so that the overview reflects what BlackBox actually recorded.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/overview` returning, for the Authenticated_Project: total traces, total incidents, total events; traces with `last_received_at` in the last 24 h, incidents with `opened_at` in the last 24 h, events with `received_at` in the last 24 h, all measured from the Clock; count of `incomplete` traces; incident counts for each of `exception`, `http_5xx`, `invariant_violation` (zero included); and the latest event `received_at` (`null` when no events exist).
2. THE Read_API SHALL compute every overview value from the platform database at request time.
3. THE Read_API SHALL omit values the server does not observe, including SDK drop counts and queue depth.
4. THE overview response SHALL include `project: {"name", "is_demo"}` of the Authenticated_Project.

### Requirement 4: Incident List

**User Story:** As an incident reviewer, I want to search and filter incidents with stable paging, so that I can find a failure quickly.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/incidents` returning a Page of incidents ordered by `opened_at DESC, id DESC`.
2. THE Read_API SHALL include for each incident: `id`, `trace_id`, `status`, `trigger`, `invariant_id`, `opened_at`, `last_seen_at`, and the Trace's `method`, `route` and `status_code` from the Request_End (each `null` when absent) and `completeness`.
3. WHERE `trigger` is given (one of the three trigger values), THE Read_API SHALL return only incidents with that trigger.
4. WHERE `completeness` is given (`complete` or `incomplete`), THE Read_API SHALL return only incidents whose Trace has that completeness.
5. WHERE `since` or `until` is given, THE Read_API SHALL filter on `opened_at`.
6. WHERE `q` is given (1 to 128 characters after trimming), THE Read_API SHALL return only incidents for which at least one holds, compared case-insensitively with SQL wildcard characters in `q` treated as literals: the Trace id string starts with `q`; the Route contains `q`; the `operation` of any Event of the Trace contains `q`.
7. WHEN several filters are given, THE Read_API SHALL return only incidents matching every filter.

### Requirement 5: Incident Detail

**User Story:** As an incident reviewer, I want one call that returns the incident and its trace summary, so that the detail page loads in one round trip.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/incidents/{id}` returning the incident fields of Requirement 4.2 plus the trace summary of Requirement 7.2.
2. IF `{id}` is not a UUID, THEN THE Read_API SHALL return HTTP 422; IF `{id}` is not an incident of the Authenticated_Project, THEN THE Read_API SHALL return HTTP 404.

### Requirement 6: Trace List

**User Story:** As a developer, I want to browse all traces including successful ones, so that I can compare normal requests with failing ones.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/traces` returning a Page of traces ordered by `last_received_at DESC, id DESC`, each item being the trace summary of Requirement 7.2.
2. WHERE `completeness` is given, THE Read_API SHALL return only traces with that completeness.
3. WHERE `status_class` is given (one of the Status_Class values), THE Read_API SHALL return only traces of that Status_Class.
4. WHERE `has_incident` is given (`true` or `false`), THE Read_API SHALL return only traces that have (or lack) an incident.

### Requirement 7: Trace Detail and Events

**User Story:** As an incident reviewer, I want the trace's integrity data and its ordered events, so that I can judge how trustworthy the evidence is.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/traces/{trace_id}` returning the trace summary.
2. THE trace summary SHALL contain: `id`, `started_at`, `ended_at`, `last_received_at`, `status`, `completeness`, `anomalies`, `out_of_order_count`, `event_count`, `incident_id` (`null` when none), and `method`, `route`, `status_code`, `duration_ms` from the Request_End (each `null` when absent).
3. THE Read_API SHALL expose `GET /api/v1/traces/{trace_id}/events` returning the Trace's events in Timeline_Order, each with `event_id`, `sequence`, `type`, `operation`, `safe_payload`, `missing_fields`, `parent_event_id`, `recorded_at`, `received_at`.
4. THE events endpoint SHALL return at most the first 1,000 events in Timeline_Order and a boolean `truncated` that is `true` when more exist.
5. IF `{trace_id}` is not a UUID, THEN THE Read_API SHALL return HTTP 422; IF the Trace is not owned by the Authenticated_Project, THEN THE Read_API SHALL return HTTP 404.

### Requirement 8: State Snapshots and Diff

**User Story:** As an incident reviewer, I want each captured pre/post state with a per-field diff, so that I can see the balance change that should not have happened.

#### Acceptance Criteria

1. THE Read_API SHALL expose `GET /api/v1/traces/{trace_id}/state` returning the Snapshots among the first 1,000 events of the Trace in Timeline_Order, each with `event_id`, `sequence`, `operation`, `pre`, `post` and `missing_fields`, plus the `truncated` flag of Requirement 7.4. The API returns no diff. The endpoint serves API consumers; the Dashboard derives Snapshots from the events response instead (Requirement 12.11).
2. IF a `state_snapshot` Event's `safe_payload` lacks `pre` or `post` or either is not an object, THEN THE Read_API SHALL treat the missing side as an empty object and keep the Event in the response.
3. THE Read_API SHALL apply the same 404 and 422 rules as Requirement 7.5.

### Area C — Dashboard

### Requirement 9: Backend-for-Frontend and Key Handling

**User Story:** As a security engineer, I want only the dashboard server to hold keys, so that no browser user can obtain them.

#### Acceptance Criteria

1. THE BFF SHALL read `DASHBOARD_API_URL`, `DASHBOARD_API_READ_KEY` and `DASHBOARD_DEMO_URL` from server-only environment variables.
2. THE Dashboard SHALL send the Read_Key to the API only from BFF code, as `Authorization: Bearer <Read_Key>`.
3. THE Dashboard SHALL keep the Read_Key and the Ingestion_Key out of every client JavaScript bundle, HTML page and BFF response delivered to the Browser.
4. WHEN the BFF relays an API error, THE BFF SHALL forward only the Error_Body `code`, `message` and `details`, without upstream headers.
5. IF the API or the Demo_Service is unreachable or times out after 5 s, THEN THE BFF SHALL return HTTP 502 with an Error_Body of code `upstream_unavailable`.
6. THE Dashboard SHALL make all API calls through one typed client module, with no ad-hoc `fetch` in components.
7. WHILE Dashboard_Mode is `public-demo`, THE BFF SHALL serve telemetry only after verifying through `GET /api/v1/overview` that the Read_Key's Project has `is_demo = true`, caching a positive result per process and re-verifying after any failed verification or upstream 401.
8. IF Dashboard_Mode is `public-demo` and the verification of 9.7 finds `is_demo = false`, THEN THE Dashboard SHALL return the Misconfigured_Response from every page and BFF route and show no telemetry.
9. WHERE Dashboard_Mode is `private`, THE Dashboard SHALL serve the Authenticated_Project's data without the demo check, and THE deployment documentation SHALL state that the Dashboard must be deployed behind external access control (reverse-proxy authentication or Coolify basic auth) because the Dashboard implements no user authentication.
10. IF `DASHBOARD_API_READ_KEY` lacks the `bbr_` prefix or `DASHBOARD_MODE` has a value other than `public-demo` or `private`, THEN THE Dashboard SHALL return the Misconfigured_Response (with code `dashboard_misconfigured` and a fixed message naming the variable) from every page and BFF route and make no API call.
11. THE Dashboard SHALL read environment variables only at request time, so that `next build` succeeds with no runtime secrets present and the build output contains no key.
12. WHEN an upstream response has status 204, THE typed client SHALL return success without parsing a body.

### Requirement 10: Overview Page

**User Story:** As a developer, I want a landing page with real metrics, recent incidents and the demo entry, so that I see the system state at a glance.

#### Acceptance Criteria

1. THE Dashboard SHALL render at `/` the metrics of Requirement 3, the 5 most recent incidents, and a link to the demo page.
2. WHEN no events exist for the project, THE Dashboard SHALL show an empty state that explains how to send data or run the demo.

### Requirement 11: Incidents List Page

**User Story:** As an incident reviewer, I want a filterable, shareable incident list, so that I can send a colleague the exact view I see.

#### Acceptance Criteria

1. THE Dashboard SHALL render at `/incidents` a table of incidents with trigger, method, route, HTTP status, completeness, opened time and short trace id.
2. THE Dashboard SHALL provide controls for `q`, `trigger`, `completeness`, `since` and `until`, and SHALL store every filter and the cursor in the URL query string.
3. WHEN the page loads with filter parameters in the URL, THE Dashboard SHALL show the same filters and results as when the parameters were set through the controls.
4. WHEN `next_cursor` is non-null, THE Dashboard SHALL show a "Load more" or "Next page" control that requests the next Page.
5. WHEN a filter returns no incidents, THE Dashboard SHALL show an empty state naming the active filters and a control to clear them.

### Requirement 12: Incident Detail Page

**User Story:** As an incident reviewer, I want a three-pane view with step-by-step rewind, so that I can walk through what happened and see the state at each step.

#### Acceptance Criteria

1. THE Dashboard SHALL render at `/incidents/{id}` a header with trigger, status, invariant id, method, Route, HTTP status, duration and opened time, and three panes: timeline, event inspector, state diff.
2. THE timeline pane SHALL list the events in Timeline_Order with Step number, sequence, type and operation, and SHALL mark the selected Step.
3. THE Dashboard SHALL provide first, previous, next and last controls and a scrubber that select a Step.
4. WHILE focus is inside the timeline pane, THE Dashboard SHALL select the previous Step on ←, the next Step on →, the first Step on Home and the last Step on End.
5. THE event inspector pane SHALL show every field of the selected Event, with `safe_payload` rendered as escaped text.
6. THE state pane SHALL show the Field_Diffs of State_At_Step, with `missing_fields` listed, and SHALL show "No state captured yet at this step" when State_At_Step is none.
7. WHEN the Trace is `incomplete`, THE Dashboard SHALL show a warning listing each Anomaly with a plain-language explanation: `missing_start` "the request start event was not received"; `missing_end` "the request end event was not received"; `sequence_gap` "one or more events between the first and last are missing"; `duplicate_sequence` "two different events share a sequence number"; `missing_parent` "an event references a parent event that was not received".
8. WHEN `out_of_order_count` is greater than 0, THE Dashboard SHALL state how many events arrived out of order and that the timeline is sorted by sequence.
9. WHEN the events response has `truncated = true`, THE Dashboard SHALL state that only the first 1,000 events are shown.
10. THE Dashboard SHALL store the selected Step in the URL query string, so that reloading the page restores the Step.
11. THE Dashboard SHALL derive the Snapshots shown in the state pane from the `state_snapshot` Events of the same events response that fills the timeline pane, so that timeline and state cannot disagree under concurrent ingestion.
12. WHEN the incident page loads, THE Dashboard SHALL fetch the incident first and then fetch the events by the incident's `trace_id`.
13. WHEN a Trace has zero events, THE Dashboard SHALL show an explicit "No events recorded for this trace" state with the rewind controls disabled.
14. IF the `step` URL parameter is out of range, THEN THE Dashboard SHALL clamp it to `0..N-1`; IF the parameter is missing or not an integer, THEN THE Dashboard SHALL select the last Step.

### Requirement 13: Trace Pages

**User Story:** As a developer, I want the same timeline for traces without incidents, so that I can inspect successful requests.

#### Acceptance Criteria

1. THE Dashboard SHALL render at `/traces` a list of traces with the filters of Requirement 6, URL-synced as in Requirement 11.2.
2. THE Dashboard SHALL render at `/traces/{trace_id}` the header, three panes, rewind controls and warnings of Requirement 12.
3. WHEN a Trace has an incident, THE trace page SHALL link to the incident page.

### Requirement 14: Page States

**User Story:** As a user, I want each page to say plainly when it is loading, empty, failing or showing partial evidence, so that I never mistake missing data for a result.

#### Acceptance Criteria

1. WHILE data for a page is loading, THE Dashboard SHALL show a loading indicator with a text label.
2. IF the BFF returns `upstream_unavailable`, THEN THE Dashboard SHALL show an "API unreachable" state with a retry control.
3. IF the BFF returns 404 for a detail page, THEN THE Dashboard SHALL show a "not found" state.
4. IF any other error occurs, THEN THE Dashboard SHALL show an error state with the Error_Body `code` and a retry control.

### Requirement 15: Visual Design and Accessibility

**User Story:** As a developer who works in dark tools all day, I want a dense, readable, keyboard-friendly interface, so that the dashboard is fast to use for everyone.

#### Acceptance Criteria

1. THE Dashboard SHALL use a dark theme in which body text has a contrast ratio of at least 4.5:1 and UI components and large text at least 3:1 against their background (WCAG 2.1 AA).
2. THE Dashboard SHALL show a text label next to every status color (trigger, completeness, HTTP status class, anomaly).
3. THE Dashboard SHALL make every interactive control reachable and operable by keyboard with a visible focus indicator.
4. THE Dashboard SHALL give every icon-only control an accessible name.
5. WHERE the user agent reports `prefers-reduced-motion: reduce`, THE Dashboard SHALL disable non-essential animations and transitions.
6. WHEN the viewport is 375 px wide, THE Dashboard SHALL stack the three panes vertically and show all content without horizontal page scrolling, except inside code or JSON blocks.
7. THE Dashboard SHALL style with Tailwind only, without inline `style` props.
8. WHEN the seeded demo incident page is requested on the local Compose stack, THE Dashboard SHALL complete server rendering within 2 s at p95 over 20 requests.

### Area D — Interactive demo

### Requirement 16: Demo Trigger Endpoint

**User Story:** As a hackathon judge, I want to trigger a real failing or succeeding checkout from the dashboard, so that I see BlackBox record a genuine incident.

#### Acceptance Criteria

1. WHERE `CHECKOUT_DEMO_ENABLED=true`, THE Demo_Service SHALL register `POST /demo/trigger` and `POST /demo/reset`; otherwise THE Demo_Service SHALL leave both routes unregistered, so that requests return HTTP 404.
2. THE Demo_Trigger SHALL accept only the body `{"scenario": "success"|"failure", "variant": "buggy"|"fixed"}` and SHALL return HTTP 422 for any other field or value.
3. WHEN a valid Demo_Trigger is received, THE Demo_Service SHALL create a new Demo_User with balance Rp 500,000 in the demo SQLite database.
4. WHEN a valid Demo_Trigger is received, THE Demo_Service SHALL run a checkout of Rp 150,000 for the Demo_User with the selected variant's checkout function through the SDK Middleware and the `capture_state("checkout", pre, post)` hook, producing exactly one Trace.
5. WHEN a valid Demo_Trigger is received, THE Demo_Service SHALL set the Request_Failure_Override for that checkout request only, to `True` for `scenario = failure` and to `False` for `scenario = success`.
6. THE Demo_Service SHALL load both the buggy and the fixed checkout functions in one process, so that both variants can be triggered without a restart.
7. WHEN the checkout completes, THE Demo_Service SHALL call the SDK flush with a timeout of at most 5 s and return HTTP 200 with `{"trace_id", "http_status", "balance_before", "balance_after", "order_count", "session_user_id"}`.
8. WHEN `scenario` is `failure` and `variant` is `buggy`, THE Demo_Trigger response SHALL report `http_status` 500, `balance_before` 500000, `balance_after` 350000 and `order_count` 0.
9. WHEN `scenario` is `failure` and `variant` is `fixed`, THE Demo_Trigger response SHALL report `http_status` 500, `balance_after` 500000 and `order_count` 0.
10. WHEN `scenario` is `success`, THE Demo_Trigger response SHALL report `http_status` 200, `balance_after` 350000 and `order_count` 1 for either variant.
11. IF a Demo_Trigger is already in progress in the process, THEN THE Demo_Service SHALL return HTTP 429 without creating a Demo_User.
12. WHEN creating a Demo_User would exceed 200 Demo_Users, THE Demo_Service SHALL delete the oldest Demo_Users and their orders until 200 remain.
13. IF `CHECKOUT_DEMO_ENABLED=true` and `SDK_PROJECT_KEY` is unset or lacks the `bbk_` prefix, THEN THE Demo_Service SHALL refuse to start and log the variable name without its value.

### Requirement 17: Per-Request Failure Injection

**User Story:** As a test author, I want demo failures scoped to one request, so that concurrent requests and the existing tests are unaffected.

#### Acceptance Criteria

1. WHILE the Request_Failure_Override is `True` in the current context, THE Checkout_Demo SHALL raise the Deterministic_Failure on the order INSERT.
2. WHILE the Request_Failure_Override is `None`, THE Checkout_Demo SHALL follow the existing global `fail_order_insert` toggle.
3. WHEN the demo checkout request ends, THE Demo_Service SHALL reset the Request_Failure_Override to its previous value, including when the request raised.
4. THE Checkout_Demo SHALL keep the `fail_order_insert` `enable()`/`disable()` interface unchanged, so that all capture-and-ingestion tests pass without modification.
5. WHILE the Request_Failure_Override is `False` in the current context, THE Checkout_Demo SHALL perform the order INSERT without the Deterministic_Failure, even when the global toggle is enabled.

### Requirement 18: Demo Reset

**User Story:** As a demo operator, I want to remove one demo session's data safely, so that resets never touch the seeded user or platform telemetry.

#### Acceptance Criteria

1. WHEN `POST /demo/reset` receives `{"session_user_id": <UUID>}` whose id is present in the `demo_users` table, THE Demo_Service SHALL delete that Demo_User and that user's orders from the demo SQLite database and return HTTP 204.
2. IF `session_user_id` is the seeded user, is absent from the `demo_users` table, or is unknown, THEN THE Demo_Service SHALL return HTTP 404 and delete nothing.
3. THE Demo_Service SHALL delete no platform telemetry; Traces, Events and Incidents expire only by the 7-day retention task.

### Requirement 19: Dashboard Demo Flow

**User Story:** As a hackathon judge, I want the dashboard to take me straight to the recorded evidence after a trigger, so that the demo shows a live result or says honestly that it is still processing.

#### Acceptance Criteria

1. THE Dashboard SHALL render at `/demo` controls to choose `scenario` and `variant`, a trigger button, and the Demo_Trigger result (HTTP status, balance before and after, order count).
2. THE BFF SHALL expose `POST /api/demo/trigger` and `POST /api/demo/reset`, forwarding only the allowlisted body fields of Requirements 16.2 and 18.1 to the Demo_Service (for reset, only a validated UUID) and returning HTTP 422 for any other body.
3. IF one client key exceeds `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR` (default 20) demo requests within the last hour, THEN THE BFF SHALL return HTTP 429 with a `Retry-After` header without calling the Demo_Service.
4. WHERE `DASHBOARD_TRUST_PROXY=true`, THE BFF SHALL key the limits by the rightmost `X-Forwarded-For` entry, which is trustworthy only behind exactly one proxy that appends or overwrites that header; otherwise THE BFF SHALL ignore `X-Forwarded-For` and count all requests in one shared bucket, because Next.js route handlers do not expose the connection peer address. (shortcut: the limiter is in-process per dashboard replica; move it to shared storage if the dashboard scales out.)
5. WHEN a Demo_Trigger returns a non-null `trace_id`, THE Dashboard SHALL poll the BFF for that Trace at least 500 ms apart, give each request an abort timeout equal to the time remaining until the Poll_Deadline, and start no request after the Poll_Deadline.
6. WHEN a polled trace summary is Trace_Ready, THE Dashboard SHALL navigate to the incident page for the `failure` scenario and to the trace page for the `success` scenario; a summary that is not Trace_Ready (including a partial Trace or an incident on an incomplete Trace) SHALL cause no navigation.
7. IF the Poll_Deadline passes without a Trace_Ready summary, THEN THE Dashboard SHALL show a "still processing" state with the `trace_id`, the latest received completeness, each Anomaly with its Requirement 12.7 text, whether an incident exists, a link to the trace page, and a "Check again" control, and SHALL show no fabricated trace or incident data.
8. IF a Demo_Trigger returns a null `trace_id`, THEN THE Dashboard SHALL start no poll and show an error state stating that no trace id was returned, with a retry control.
9. IF a BFF POST request declares a `Content-Length` above 1 KiB, THEN THE BFF SHALL return HTTP 413 `payload_too_large` before reading the body; IF the streamed body exceeds 1 KiB while being read, THEN THE BFF SHALL stop reading and return HTTP 413 `payload_too_large`.
10. THE BFF rate limiter SHALL hold at most 10,000 client keys per limit, removing the expired entries of the accessed key on each access and sweeping all expired entries when the cap is reached; IF the cap is still reached after the sweep, THEN THE BFF SHALL count the new key in one shared overflow bucket.
11. THE BFF SHALL expose `GET /api/traces/{id}` that returns HTTP 422 for a non-UUID id, applies its own per-client-key limit of 120 requests per minute (HTTP 429 with `Retry-After`), and returns only `id`, `status`, `completeness`, `anomalies` and `incident_id`.
12. THE Dashboard SHALL show no "verified" or "fixed" verdict language on the demo page or any result; the `fixed` variant result SHALL be labelled as the corrected code path's balance outcome.

### Area E — Deployment and security

### Requirement 20: Compose and Configuration

**User Story:** As an operator, I want the demo stack to expose only the dashboard and the API, so that the demo service cannot be called directly from outside.

#### Acceptance Criteria

1. THE `docker-compose.yml` SHALL add a `dashboard` service on port 3000 attached to the `internal` and `public` networks.
2. THE `docker-compose.yml` SHALL attach `checkout-demo` only to the `internal` network with no published port, and set `CHECKOUT_DEMO_ENABLED=true` for it.
3. THE `.env.example` SHALL list `BLACKBOX_BOOTSTRAP_READ_KEY`, `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO`, `DASHBOARD_MODE`, `DASHBOARD_API_URL`, `DASHBOARD_API_READ_KEY`, `DASHBOARD_DEMO_URL`, `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR`, `DASHBOARD_TRUST_PROXY` and `CHECKOUT_DEMO_ENABLED` with placeholder values.
4. THE `security.md` steering SHALL state the demo trigger limit as `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR` per client IP with default 20, and that each trigger uses an isolated synthetic Demo_User.
5. THE `docker-compose.yml` SHALL mount the Docker socket into no service.
6. THE `docker-compose.yml` SHALL bootstrap a dedicated Demo_Project with `BLACKBOX_BOOTSTRAP_PROJECT_NAME=blackbox-demo` and `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true`, and run the Dashboard with `DASHBOARD_MODE=public-demo`.
7. THE README SHALL document both Dashboard_Modes and state that `private` mode requires external access control in front of the Dashboard.
8. THE dashboard image build SHALL receive no secrets, and `next build` SHALL succeed with no `DASHBOARD_*` variables set.

### Requirement 21: Untrusted Captured Data

**User Story:** As a security engineer, I want captured text treated as data in the UI, so that a malicious payload cannot run script in a reviewer's browser.

#### Acceptance Criteria

1. THE Dashboard SHALL render every captured string (operation, route, payload keys and values, missing fields) as escaped text, without `dangerouslySetInnerHTML` or equivalent raw-HTML insertion.
2. THE Dashboard SHALL render captured values without turning them into links.

### Requirement 23: Error Bodies Without Input Echo

**User Story:** As a security engineer, I want every error body outside the API to use fixed text, so that a crafted input cannot reflect secrets or script through an error.

#### Acceptance Criteria

1. THE BFF and THE Demo_Service SHALL build every error body from a fixed message per error code and field paths with reason codes only, without request values.
2. THE BFF and THE Demo_Service SHALL report a Forbidden_Key field path segment as `"<redacted>"`, as in Requirement 2.8.

### Area F — Testing

### Requirement 22: Test Coverage

**User Story:** As the maintainer, I want the full chain proven by automated tests, so that the demo is real and stays real.

#### Acceptance Criteria

1. THE test suite SHALL include API integration tests against real PostgreSQL for every Read_API endpoint, covering success, 401 (no key, unknown key, Ingestion_Key), 404 (unknown and foreign id), and 422 (each invalid parameter class).
2. THE test suite SHALL include cross-project read isolation tests in which Project B's Read_Key receives no row, count or id of Project A from any Read_API endpoint, and receives HTTP 404 for Project A's incident and trace ids.
3. THE test suite SHALL include a test that a Read_Key posting to the Collector receives HTTP 401 and stores nothing.
4. THE test suite SHALL include Demo_Service tests for each scenario and variant pair, for HTTP 404 when `CHECKOUT_DEMO_ENABLED` is unset, for 422 on non-allowlisted bodies, for 429 on concurrent triggers, for pruning above 200 Demo_Users, and for reset refusing the seeded user.
5. THE test suite SHALL include Vitest unit tests for the Dashboard's pure functions: Field_Diff, State_At_Step, Step navigation, URL filter serialization, and anomaly explanations.
6. THE test suite SHALL include Playwright E2E tests, located in `apps/dashboard/e2e/`, against the Compose stack in which a `failure`/`buggy` trigger ends on the incident page showing trigger `http_5xx` and balance 500,000 → 350,000, and a `success` trigger ends on a trace page with no incident.
7. THE test suite SHALL include a Playwright test that the configured Read_Key and Ingestion_Key values appear in no HTML page, JavaScript bundle or BFF response received by the Browser.
8. WHEN the incident-explorer changes are complete, THE existing capture-and-ingestion test suite SHALL pass unchanged.
9. THE test suite SHALL include a test in which an extra body field `api_key` (and an unknown query parameter `token`) produces an Error_Body `field` of `"<redacted>"`, while the existing `project_id` and `user_email` expectations stay unchanged.
10. THE test suite SHALL include tests for Dashboard_Mode: `public-demo` against a non-demo Project returns the Misconfigured_Response on pages and BFF routes; a Read_Key without `bbr_` is refused; `private` serves data.

---

## Correctness Properties

Python properties use Hypothesis (`max_examples=200` in CI, 50 locally); TypeScript properties use fast-check under Vitest.

### CP-1: Read/Ingest Key Separation (prop_key_separation)

For any Project and any key, the key authorizes the Read_API if and only if its SHA-256 equals `read_key_hash`, and authorizes the Collector if and only if it equals `key_hash`; no key does both.

- Covers: Requirement 1.
- Test approach: example-based integration tests over each key kind against every endpoint.

### CP-2: Read Isolation (prop_read_isolation)

For any data set split across two Projects, every Read_API response for Project B equals the response computed with Project A's rows deleted, and every Project A id returns 404 to Project B.

- Covers: Requirements 1.8, 1.9, 3–8.
- Test approach: property-based against PostgreSQL.

### CP-3: Pagination Exactness (prop_pagination_exact)

For any fixed data set, filter combination and `limit`, following `next_cursor` until `null` returns every matching row exactly once, in the endpoint's sort order, and the concatenation equals one unpaginated SQL query with the same filters.

- Covers: Requirements 2.3–2.5, 4, 6.
- Test approach: property-based against PostgreSQL, including ties on `opened_at` and `last_received_at`.

### CP-4: Filter Semantics (prop_filter_model)

For any data set and filters (including `q` containing `%`, `_` and mixed case), the set of returned incidents equals the set selected by a Python reference model of Requirements 4.3–4.7.

- Covers: Requirement 4.
- Test approach: property-based against PostgreSQL.

### CP-5: Events Order Equals Timeline (prop_events_match_timeline)

For any Trace, the events endpoint returns exactly the rows of `get_timeline` in the same order (first 1,000 when truncated).

- Covers: Requirement 7.3, 7.4.
- Test approach: property-based over permuted, duplicated-sequence event sets ingested through the Collector.

### CP-6: Metrics Ground Truth (prop_overview_matches_sql)

For any data set and Clock value, each overview value equals an independent SQL count over the same Project.

- Covers: Requirement 3.
- Test approach: property-based against PostgreSQL with an injected Clock.

### CP-7: Field Diff Correctness (prop_field_diff)

For any `pre` and `post` objects, the Field_Diffs cover exactly the union of their keys once each, sorted by name, and each `change` equals `added`, `removed`, `changed` or `unchanged` by key presence and JSON value equality. The Dashboard is the only implementation.

- Covers: Requirements 8, 12.6.
- Test approach: property-based in TypeScript (fast-check under Vitest).

### CP-8: Rewind State (prop_state_at_step)

For any event list in Timeline_Order (including an empty list) and any Step input (including out-of-range numbers, negative numbers, non-integers, `NaN` and arbitrary URL strings), the selected Step stays within `0..N-1` when `N ≥ 1` and is none when `N = 0`; a missing or non-integer input selects the last Step; State_At_Step, computed from the `state_snapshot` Events of that same list, is the Snapshot with the greatest Step not exceeding the selected Step, or none if no Snapshot precedes it.

- Covers: Requirement 12.3, 12.4, 12.6, 12.10, 12.11, 12.13, 12.14.
- Test approach: property-based with fast-check.

### CP-9: Demo Balance Outcomes (invariant_demo_outcomes)

For each `(scenario, variant)` pair, the Demo_Trigger response and the demo database match Requirements 16.8–16.10, the seeded user's balance and orders are unchanged, and exactly one new Trace is stored, on each of 5 repeats.

- Covers: Requirements 16, 17. The `fixed` outcome is a balance check of the corrected code path, not fix verification.
- Test approach: example-based integration with the real SDK and Collector.

### CP-10: Failure Override Scope (prop_override_scoped)

For any interleaving of concurrent checkout requests with Request_Failure_Override `True`, `False` or `None`, and either global toggle state, a request fails the order INSERT if and only if its override is `True`, or its override is `None` and the global toggle is on; the global toggle state is unchanged afterwards.

- Covers: Requirements 16.5, 17.
- Test approach: property-based over generated request interleavings.

### CP-11: No Key Reaches the Browser (invariant_no_key_in_browser)

For any page and BFF route, no response delivered to the Browser contains the Read_Key or the Ingestion_Key value.

- Covers: Requirements 9.1–9.3, 9.11, 20.8, 22.7.
- Test approach: Playwright E2E capturing all responses on every page.

### CP-12: Honest Demo Result (invariant_no_fabrication)

For any sequence of poll results (not found, partial Trace, complete Trace without incident, incident on an incomplete Trace, Trace_Ready, upstream error, slow responses) and any `trace_id` including `null`: no poll starts when `trace_id` is null; no request starts after the Poll_Deadline and each request's abort timeout is at most the time remaining; the Dashboard navigates only after a fetched summary is Trace_Ready for the scenario; otherwise it ends in the "still processing" state showing only the latest summary actually received.

- Covers: Requirements 3.3, 19.5–19.8.
- Test approach: property-based with fast-check over generated poll-result sequences and latencies, using an injected clock and sleep, plus the E2E of Requirement 22.6.
