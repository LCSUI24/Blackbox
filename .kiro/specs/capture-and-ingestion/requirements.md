# Requirements Document

## Introduction

This document specifies the requirements for the **capture-and-ingestion** feature of BlackBox. The feature covers the synthetic checkout demo application, the Python instrumentation SDK, trace correlation and event sequencing, sensitive data redaction, authenticated batch event ingestion, PostgreSQL event storage with project isolation and trace integrity, and automatic incident detection.

Excluded from this document: frontend dashboard UI, AI analysis, regression test generator, replay execution, and all P1/P2 capabilities. Replay architecture constraints (orchestrator/sandbox split, isolation, outcome classification) live in `.kiro/steering/tech.md`, `.kiro/steering/security.md` and the replay-and-verification spec.

The flagship scenario driving these requirements is: a synthetic user (Rp 500,000 balance) attempts a Rp 150,000 checkout. The buggy application commits the debit before an order-insert failure, catches the failure and returns a handled HTTP 500, leaving the balance at Rp 350,000 with no order. The fixed application wraps both operations in a single atomic transaction with rollback, leaving the balance unchanged. The SDK captures the request and the pre/post state; the collector authenticates, validates, redacts, deduplicates and stores the events; and the API opens an incident for the trace because of the handled 5xx.

**Delivery.** The Compose file for this spec defines only `db`, `api` and `checkout-demo`. The first milestone is a working vertical slice: buggy checkout → SDK → ingestion → incident row.

---

## Glossary

- **Checkout_Demo**: The bundled FastAPI example application located at `examples/checkout-demo/`. Available in two sub-variants: `buggy/` and `fixed/`.
- **Buggy_App**: The variant of Checkout_Demo at `examples/checkout-demo/buggy/` that commits the debit before the order-insert, exposing the invariant violation.
- **Fixed_App**: The variant of Checkout_Demo at `examples/checkout-demo/fixed/` that wraps debit and order creation in one atomic transaction.
- **SDK**: The BlackBox Python instrumentation library located at `packages/blackbox-sdk/`. Provides middleware and explicit hooks.
- **Middleware**: The pure ASGI middleware component of the SDK (`BlackBoxMiddleware`) that wraps every request to capture trace metadata.
- **Route_Template**: The path template of the matched route, read from `scope["route"].path` (for example `/checkout`, `/users/{user_id}`). Requests with no matched route use the value `"<unmatched>"`.
- **Batch_Sender**: The SDK component responsible for flushing the in-process queue and delivering events to the Collector.
- **Collector**: The `POST /api/v1/events/batch` endpoint of the backend API service (`services/api/`).
- **API**: The FastAPI backend service (`services/api/`) that hosts the Collector and all other platform endpoints.
- **Event_Queue**: The bounded, non-blocking in-process buffer inside the SDK that holds captured events before they are flushed by the Batch_Sender.
- **Trace**: A single request lifecycle identified by a unique `trace_id` UUID. All events emitted during one request share the same `trace_id`.
- **Event**: A single captured observation within a Trace. Has a type, an `event_id` UUID, a `sequence` number, a `recorded_at` UTC timestamp, an `operation`, a `safe_payload`, an optional `missing_fields` list and an optional `parent_event_id`.
- **Event_Type**: One of: `request_start`, `domain_event`, `state_snapshot`, `exception`, `request_end`.
- **received_at**: The server-side UTC timestamp at which the API received the batch containing an Event.
- **Safe_Field_Schema**: The developer-configured mapping `{operation: {field: type}}`, supplied at SDK initialization, that declares which operations and which payload fields with which types (`str`, `int`, `float`, `bool`) the SDK may capture.
- **Forbidden_Key**: A payload key whose normalized name (lowercase; `-`, `.` and spaces replaced with `_`) equals one of the words `password`, `passwd`, `secret`, `token`, `key`, `authorization`, `auth`, `cookie`, `session`, `credential`, `credentials`, `credit_card`, `card_number`, `cvv`, `ssn`, `pin`, or ends with `_` followed by one of those words.
- **Redaction_Module**: The single shared module `blackbox.redaction` in the SDK package that removes Forbidden_Keys recursively. The API imports the same module.
- **Redaction_Pipeline**: Safe_Field_Schema filtering in the SDK, followed by Redaction_Module redaction in the SDK before enqueue and again in the API before persistence.
- **Project_Key**: A bearer token with prefix `bbk_` and 256 bits of randomness that authenticates an SDK instance to the Collector. The API stores only its SHA-256 hash.
- **Project**: A row in the `projects` table, identified by `id` and looked up by the SHA-256 hash of its Project_Key.
- **Bootstrap**: The API startup step that upserts one Project from `BLACKBOX_BOOTSTRAP_PROJECT_NAME` and `BLACKBOX_BOOTSTRAP_PROJECT_KEY`.
- **Incident_Trigger**: One of: an `exception` Event (`trigger = 'exception'`); a `request_end` Event with `status_code >= 500` (`trigger = 'http_5xx'`); a `domain_event` Event with operation `invariant_violation` (`trigger = 'invariant_violation'`).
- **Incident**: A row in the `incidents` table, at most one per `(project_id, trace_id)`, opened when the first Incident_Trigger for that Trace is ingested. Initial status is `OPEN`.
- **Anomaly**: One of `missing_start`, `missing_end`, `sequence_gap`, `duplicate_sequence`, `missing_parent`, stored on a Trace to explain why the Trace is incomplete.
- **Duplicate_Sequence**: Two Events with different `event_id` values and the same `sequence` within one Trace.
- **Out_Of_Order_Event**: An Event whose `sequence` is lower than the highest `sequence` already stored for its Trace when the Event is received.
- **Clock**: An injectable time source used by the API for `received_at`, rate limiting and retention, so that tests control time.
- **Drop_Counter**: An SDK-internal counter incremented each time a whole Event is discarded (queue full, no active trace, undeclared operation, SDK internal failure, or failed delivery). Dropped payload fields (undeclared or wrongly typed) do not increment the Drop_Counter. Read through `get_drop_count()`.
- **fail_order_insert**: A test fixture flag in the Checkout_Demo that, when enabled, causes every order-INSERT to raise a deterministic exception.
- **Deterministic_Failure**: An exception raised unconditionally by `fail_order_insert` whenever it is enabled, with no randomness.
- **Characterization_Test**: A test that pins the actual behavior of one Checkout_Demo variant.
- **Regression_Test**: The single test `test_failed_checkout_keeps_balance`, identical for both variants, that asserts the checkout invariant.

---

## Requirements

### Requirement 1: Buggy Checkout Demo Application

**User Story:** As a developer using BlackBox, I want a buggy FastAPI checkout application that demonstrates the invariant violation, so that I can record a real incident with observable business-state corruption.

#### Acceptance Criteria

1. THE Buggy_App SHALL expose a `POST /checkout` endpoint that accepts a JSON body containing `user_id` (UUID string) and `amount` (integer, Rp).
2. WHEN a `POST /checkout` request is received with a valid `user_id` and `amount`, THE Buggy_App SHALL execute the debit (reduce the user's balance by `amount`) as a committed database write before attempting to create the order record.
3. WHEN `fail_order_insert` is enabled and a `POST /checkout` request is received, THE Buggy_App SHALL catch the Deterministic_Failure raised during the order INSERT, return a handled HTTP 500, leave the user balance reduced by `amount`, and leave the order count for that user unchanged at zero.
4. WHEN `fail_order_insert` is enabled and an initial user balance is Rp 500,000 and `amount` is Rp 150,000, THE Buggy_App SHALL return HTTP 500 and leave the persisted balance at Rp 350,000 with zero orders for that user.
5. THE Buggy_App SHALL use its own SQLite database file as its storage backend.
6. THE Buggy_App SHALL be located entirely within `examples/checkout-demo/buggy/` and SHALL NOT share database connections, files, volumes or credentials with the Fixed_App or any platform service.
7. THE Buggy_App SHALL provide a deterministic seed function that initialises a user record with a fixed UUID (`00000000-0000-0000-0000-000000000001`) and balance Rp 500,000 for use in tests.
8. WHEN a `POST /checkout` request completes, THE Buggy_App SHALL call `capture_state` for operation `checkout` with `pre` and `post` dicts containing `balance` and `order_count` for the user.
9. WHEN the Buggy_App returns the handled HTTP 500 under the SDK, THE API SHALL open exactly one Incident for that Trace with `trigger = 'http_5xx'`.

---

### Requirement 2: Fixed Checkout Demo Application

**User Story:** As a developer using BlackBox, I want a fixed FastAPI checkout application that resolves the invariant violation, so that I can demonstrate that the same regression test passes after the fix.

#### Acceptance Criteria

1. THE Fixed_App SHALL expose a `POST /checkout` endpoint with the same request schema as the Buggy_App (`user_id`, `amount`).
2. WHEN a `POST /checkout` request is received with a valid `user_id` and `amount`, THE Fixed_App SHALL execute the debit and the order creation within a single atomic database transaction.
3. WHEN `fail_order_insert` is enabled and a `POST /checkout` request is received, THE Fixed_App SHALL roll back the entire transaction (restoring the balance), return HTTP 500, leave the user balance unchanged, and leave the order count for that user unchanged at zero.
4. WHEN `fail_order_insert` is enabled and an initial user balance is Rp 500,000 and `amount` is Rp 150,000, THE Fixed_App SHALL return HTTP 500 and leave the persisted balance at Rp 500,000 with zero orders for that user.
5. THE Fixed_App SHALL use its own SQLite database file as its storage backend and SHALL NOT share database connections, files, volumes or credentials with the Buggy_App or any platform service.
6. THE Fixed_App SHALL be located entirely within `examples/checkout-demo/fixed/`.
7. THE Fixed_App SHALL provide the same deterministic seed function (same fixed UUID, same initial balance) as the Buggy_App.
8. WHEN a `POST /checkout` request completes, THE Fixed_App SHALL call `capture_state` for operation `checkout` with `pre` and `post` dicts containing `balance` and `order_count` for the user.

---

### Requirement 3: Deterministic Failure Injection

**User Story:** As a test author, I want a reliable way to force the order-insert to fail on every invocation, so that the incident scenario is reproducible with zero flakiness.

#### Acceptance Criteria

1. THE Checkout_Demo SHALL provide a `fail_order_insert` fixture with `enable()` and `disable()` methods that, when enabled, causes every order INSERT operation to raise a Deterministic_Failure exception unconditionally.
2. WHEN `fail_order_insert` is enabled, THE Checkout_Demo SHALL raise the Deterministic_Failure on every invocation without any randomness or timing dependency.
3. WHEN `fail_order_insert` is disabled, THE Checkout_Demo SHALL execute the order INSERT normally.
4. THE Checkout_Demo SHALL allow `fail_order_insert` to be toggled between enabled and disabled within a single test session without restarting the application.
5. IF `fail_order_insert` is enabled before a request and disabled after, THEN THE Checkout_Demo SHALL apply the failure only to requests that arrive while it is enabled.
6. THE Checkout_Demo test fixtures SHALL create one SQLite file per test run and delete the file after the run.

---

### Requirement 4: SDK ASGI Middleware

**User Story:** As a backend developer, I want the SDK middleware to automatically capture request metadata on every FastAPI request, so that I do not have to add instrumentation to each endpoint manually.

#### Acceptance Criteria

1. THE Middleware SHALL be a pure ASGI middleware that wraps the application callable without using `BaseHTTPMiddleware` and without per-endpoint code changes.
2. WHEN a request enters the Middleware, THE Middleware SHALL generate a unique `trace_id` UUID, store the `trace_id` and a fresh sequence counter in a `contextvars.ContextVar` for the duration of that request, and emit a `request_start` Event at sequence 1.
3. THE Middleware SHALL capture the HTTP status code by wrapping `send` and reading `status` from the `http.response.start` message.
4. THE Middleware SHALL record the Route_Template from `scope["route"].path` after routing, and SHALL record `"<unmatched>"` when no route matched; the resolved request path SHALL NOT be recorded.
5. THE Middleware SHALL measure request duration in milliseconds using a monotonic clock source.
6. WHEN a request finishes, THE Middleware SHALL emit a `request_end` Event whose `safe_payload` contains `method`, `route` (the Route_Template), `status_code` and `duration_ms`, for every request including requests that end in an unhandled exception.
7. IF an unhandled exception propagates through the Middleware, THEN THE Middleware SHALL emit an `exception` Event containing the sanitized exception data defined in Requirement 9, emit the `request_end` Event with `status_code` 500 when no `http.response.start` message was sent, and re-raise the same exception object with a bare `raise`.
8. THE Middleware SHALL forward every ASGI response message to the original `send` unchanged, so that status code, headers and body are identical to the uninstrumented application.
9. IF any SDK instrumentation step raises an exception, THEN THE Middleware SHALL swallow that exception, increment the Drop_Counter, and continue forwarding the request and response unchanged.
10. IF the Event_Queue is full when the Middleware attempts to enqueue an Event, THEN THE Middleware SHALL increment the Drop_Counter and discard the Event without blocking the request.

---

### Requirement 5: Explicit SDK Hooks

**User Story:** As a backend developer, I want explicit hooks to record domain events, state snapshots and invariant violations at points of business significance, so that the captured timeline includes pre- and post-state context for key operations.

#### Acceptance Criteria

1. THE SDK SHALL expose a `record_event(operation, payload)` function that enqueues a `domain_event` Event carrying the `operation` name and the `payload` after the Redaction_Pipeline.
2. THE SDK SHALL expose a `capture_state(operation, pre, post)` function that enqueues a `state_snapshot` Event whose `safe_payload` is `{"pre": ..., "post": ...}`, with the Safe_Field_Schema for `operation` applied to both `pre` and `post` before the Redaction_Module runs.
3. THE SDK SHALL expose a `report_invariant_violation(invariant_id, details)` function that enqueues a `domain_event` Event with operation `invariant_violation`, the string `invariant_id` in `safe_payload`, and `details` filtered by the Safe_Field_Schema declared for `invariant_violation`.
4. WHEN any hook is called inside an active request context, THE SDK SHALL attach the current `trace_id` and assign the next sequence number for that trace before enqueuing.
5. IF any hook is called outside an active request context (no `trace_id` in the `ContextVar`), THEN THE SDK SHALL discard the event and increment the Drop_Counter.
6. IF the Event_Queue is full when a hook attempts to enqueue, THEN THE SDK SHALL increment the Drop_Counter and discard the event without blocking the calling thread.
7. IF any internal failure occurs inside a hook, THEN THE SDK SHALL swallow the failure, increment the Drop_Counter and return `None` to the caller.

---

### Requirement 6: Trace Propagation and Event Sequencing

**User Story:** As an incident reviewer, I want every event in a trace to carry a consistent trace ID and a strictly ordered sequence number, so that I can reconstruct the exact order of operations during the incident.

#### Acceptance Criteria

1. THE SDK SHALL assign a single `trace_id` UUID to all Events emitted during one request lifecycle, stored and read via a `contextvars.ContextVar` that is isolated per async task or thread.
2. THE SDK SHALL maintain an atomic sequence counter per trace that starts at 1 for the `request_start` Event and increments by 1 for each subsequent Event, so that the sequences of one request are exactly `1..N`.
3. THE SDK SHALL assign `recorded_at` as the UTC wall-clock timestamp at the moment the event is enqueued, before any batching delay.
4. WHERE a child Event is logically caused by a parent Event, THE SDK SHALL accept an optional `parent_event_id` argument on `record_event` and `capture_state` and include the value in the enqueued Event.
5. WHEN two separate concurrent requests are processed, THE SDK SHALL maintain independent `trace_id` values and independent sequence counters for each request.
6. WHEN an Event is received, THE API SHALL record `received_at` from the Clock.

---

### Requirement 7: SDK Safe-Field Schemas

**User Story:** As a security-conscious developer, I want the SDK to keep only the operations and fields I have explicitly declared, with their declared types, so that sensitive data never leaves the application process in captured events.

#### Acceptance Criteria

1. THE SDK SHALL accept a Safe_Field_Schema `{operation: {field: type}}` at `init(...)` time.
2. IF `record_event` or `capture_state` is called with an operation absent from the Safe_Field_Schema, THEN THE SDK SHALL discard the event and increment the Drop_Counter.
3. WHEN a payload is filtered, THE SDK SHALL drop every field not declared for that operation from the payload and leave the Drop_Counter unchanged.
4. IF a declared field holds a value whose type differs from the declared type, THEN THE SDK SHALL drop that field; a `bool` value for an `int` or `float` field counts as a wrong type.
5. WHEN a declared field is absent from the payload or dropped for wrong type, THE SDK SHALL add the field path (for example `pre.balance`) to the Event's `missing_fields` list.
6. WHEN no Safe_Field_Schema is configured, THE SDK SHALL treat the schema as empty, so that every `record_event` and `capture_state` call is discarded and counted while Middleware Events are still emitted.
7. THE SDK SHALL apply Safe_Field_Schema filtering before the event is placed on the Event_Queue.

---

### Requirement 8: SDK Bounded Queue and Batch Sender

**User Story:** As a site reliability engineer, I want the SDK to buffer events in a bounded queue and flush them in the background, so that a slow or unavailable collector never degrades application performance.

#### Acceptance Criteria

1. THE Event_Queue SHALL have a fixed maximum capacity configured at SDK initialization time, with a documented default of 1,000 events.
2. WHEN the Event_Queue reaches its maximum capacity, THE SDK SHALL discard the incoming Event and increment the Drop_Counter without blocking the calling thread.
3. THE Batch_Sender SHALL send batches of 1 to 100 events to `POST /api/v1/events/batch` with an `Authorization: Bearer <project_key>` header and a JSON body of the form `{"events": [...]}`.
4. IF the Collector returns a 5xx response or the connection fails, THEN THE Batch_Sender SHALL retry the batch once, and IF the retry also fails, THEN THE Batch_Sender SHALL discard the batch and add its event count to the Drop_Counter.
5. IF the Collector returns a 4xx response, THEN THE Batch_Sender SHALL discard the batch without retry and add its event count to the Drop_Counter.
6. WHEN the Batch_Sender logs a delivery failure, THE Batch_Sender SHALL log only the status code or error class and the event count, without payload content or the Project_Key.
7. THE Batch_Sender SHALL run on a background thread that is separate from the application request thread, so that delivery errors and latency never reach the request.
8. IF `init(...)` is called with a collector URL whose scheme is not `https`, whose host is not `localhost` or `127.0.0.1`, and with `allow_insecure_http` False, THEN THE SDK SHALL reject the configuration by raising a configuration error from `init(...)`.
9. THE SDK SHALL expose the current Drop_Counter value through a `get_drop_count()` function.
10. THE SDK SHALL accept an `allow_insecure_http` boolean in the `init(...)` config, also settable through the env variable `SDK_ALLOW_INSECURE_HTTP=true`, with a default of False. Only the local Compose file sets `SDK_ALLOW_INSECURE_HTTP=true`, for the collector URL `http://api:8000`.

---

### Requirement 9: Sensitive Data Redaction — SDK Side

**User Story:** As a security engineer, I want sensitive data removed at the source before events are queued, so that secrets are never transmitted to the collector.

#### Acceptance Criteria

1. WHEN an Event is built, THE SDK SHALL run the Redaction_Module on `safe_payload` after Safe_Field_Schema filtering and before the event is placed on the Event_Queue.
2. THE Redaction_Module SHALL remove every Forbidden_Key at any depth inside dicts and inside dicts nested in lists, without changing any key that is not a Forbidden_Key.
3. IF a payload exceeds a nesting depth of 16, THEN THE SDK SHALL discard the event and increment the Drop_Counter.
4. WHEN the Redaction_Module removes keys, THE Redaction_Module SHALL log only the count of removed keys.
5. WHEN capturing an exception, THE SDK SHALL include only the exception class name and the raising frame's file path relative to the app root, function name and line number; `str(exc)`, exception arguments, local variables and full tracebacks SHALL NOT be captured.
6. THE SDK SHALL NOT capture request bodies, response bodies, query strings, headers, cookies, client IP or user agent.

---

### Requirement 10: Sensitive Data Redaction — Server Side

**User Story:** As a security engineer, I want the server to recursively remove all forbidden keys from every inbound event payload regardless of nesting depth, so that client-side SDK bugs or version mismatches cannot result in secret persistence.

#### Acceptance Criteria

1. WHEN an event batch passes validation, THE API SHALL run the shared Redaction_Module on every event's `safe_payload` before writing any data to the database.
2. THE API SHALL import the Redaction_Module from the SDK package so that SDK and API use one implementation.
3. THE API SHALL persist only the redacted version of `safe_payload`; the pre-redaction payload SHALL NOT be written to the database or logged.
4. WHEN an event passes redaction, THE API SHALL continue processing the event; redaction alone SHALL NOT reject the event.
5. THE API SHALL NOT log raw request bodies, payload values or Project_Keys.

---

### Requirement 11: Authenticated Batch Event Ingestion

**User Story:** As a platform operator, I want the batch ingestion endpoint to authenticate every request with a project key and enforce payload limits, so that only authorized SDK instances can write events and the platform is protected from abuse.

#### Acceptance Criteria

1. THE Collector SHALL accept `POST /api/v1/events/batch` requests whose JSON body is `{"events": [...]}` containing 1 to 100 event objects.
2. WHEN a request is received, THE Collector SHALL extract the bearer token from the `Authorization: Bearer <project_key>` header, compute its SHA-256 hash, look up the Project by the indexed `key_hash` column, and compare hashes in constant time.
3. IF the `Authorization` header is absent or the token matches no Project, THEN THE Collector SHALL return HTTP 401 and process no events.
4. IF the request body exceeds 1 MiB, THEN THE Collector SHALL return HTTP 413 and process no events.
5. IF the authenticated Project has submitted more than 60 batches within the preceding 60 seconds according to the Clock, THEN THE Collector SHALL return HTTP 429 with a `Retry-After` header and process no events; previously accepted events SHALL remain unaffected. (shortcut: the limiter is in-process, so it is per API replica; move it to PostgreSQL if the API scales out.)
6. THE Collector SHALL validate the following fields on every event and forbid any other field: `event_id` (UUID), `trace_id` (UUID), `sequence` (positive integer), `recorded_at` (UTC ISO-8601 datetime), `type` (one of the five Event_Types), `operation` (string of 1 to 128 characters), `safe_payload` (dict of nesting depth at most 16 and serialized size at most 32 KiB), optional `missing_fields` (list of strings), optional `parent_event_id` (UUID).
7. IF any event in the batch fails validation, including a client-supplied `project_id` or any other unknown field, THEN THE Collector SHALL return HTTP 422 and persist no events from the batch.
8. THE API SHALL return every error with the body `{"error": {"code", "message", "details": [{"event_index", "field", "reason"}]}}`, where `details` carry field paths and reason codes and never input values.
9. THE Collector SHALL validate the whole batch before any write, and WHEN all validations pass, THE Collector SHALL persist the batch in one database transaction, commit the transaction, and then return HTTP 202 with body `{"accepted": <int>, "duplicates": <int>}`.
10. WHEN the API starts with `BLACKBOX_BOOTSTRAP_PROJECT_NAME` and `BLACKBOX_BOOTSTRAP_PROJECT_KEY` set, THE API SHALL upsert one Project keyed by the SHA-256 hash of the key, so that repeated starts leave exactly one row for that key.
11. IF `BLACKBOX_BOOTSTRAP_PROJECT_KEY` is set without the `bbk_` prefix, THEN THE API SHALL refuse to start and log the variable name without its value.
12. THE API SHALL provide a local command that generates a Project_Key with prefix `bbk_` and 256 bits from a cryptographically secure source and prints the key once.
13. THE API SHALL expose no public endpoint for creating Projects.

---

### Requirement 12: Event Deduplication

**User Story:** As a platform operator, I want duplicate events (same project and event_id) to be silently dropped, so that SDK retries and network replays do not create duplicate timeline entries.

#### Acceptance Criteria

1. THE API SHALL treat `(project_id, event_id)` as the primary key of the `events` table.
2. WHEN an event is received with a `(project_id, event_id)` pair that already exists, THE API SHALL discard the duplicate, keep the stored row unchanged, and continue processing remaining events in the batch.
3. WHEN duplicates are discarded from an otherwise valid batch, THE Collector SHALL return HTTP 202 and count the discarded events in `duplicates`.
4. WHEN a batch contains multiple events with the same `event_id`, THE API SHALL persist exactly one copy and count the rest in `duplicates`.

---

### Requirement 13: PostgreSQL Event Storage

**User Story:** As a backend developer, I want events persisted in a structured PostgreSQL schema with composite keys and indexes, so that timeline queries are fast and data integrity and project isolation are enforced by the database.

#### Acceptance Criteria

1. THE API SHALL maintain a `projects` table with columns: `id` (UUID, primary key), `key_hash` (text, SHA-256 hex of the Project_Key, unique and indexed), `name` (text).
2. THE API SHALL maintain a `traces` table with primary key `(project_id, id)`, a foreign key `project_id → projects.id`, and columns `started_at` (UTC timestamp, nullable), `ended_at` (UTC timestamp, nullable), `last_received_at` (UTC timestamp), `status` (integer HTTP status from `request_end`, nullable), `completeness` (`complete` or `incomplete`), `anomalies` (text array of Anomaly values, default empty), `out_of_order_count` (integer).
3. THE API SHALL maintain an `events` table with primary key `(project_id, event_id)` and columns `trace_id` (UUID), `sequence` (integer), `type` (text), `operation` (text), `safe_payload` (JSONB), `missing_fields` (JSONB list), `recorded_at` (UTC timestamp), `received_at` (UTC timestamp), `parent_event_id` (UUID, nullable).
4. THE API SHALL enforce a composite foreign key `events(project_id, trace_id) → traces(project_id, id)`.
5. THE API SHALL store `parent_event_id` without a foreign key, so that late parents are accepted and resolved only against events of the same `project_id`.
6. THE API SHALL create an index on `events(project_id, trace_id, sequence, received_at)` to support timeline queries.
7. THE API SHALL provide a timeline query that returns a Trace's events ordered by `sequence ASC, received_at ASC, event_id ASC`, filtered by the authenticated `project_id`.
8. WHEN a batch references a `trace_id` not yet present for the authenticated Project, THE API SHALL create the `traces` row in the same transaction before inserting the events.
9. THE API SHALL run an hourly retention task that hard-deletes every Trace whose `last_received_at` is older than 7 days according to the Clock, together with the Trace's events and Incident.
10. THE API SHALL manage all schema changes through Alembic migrations in `services/api/alembic/`.

---

### Requirement 14: Automatic Incident Detection

**User Story:** As an incident reviewer, I want an incident record to be created automatically when a request fails, raises, or reports an invariant violation, so that handled errors such as the buggy checkout's HTTP 500 are not missed.

#### Acceptance Criteria

1. THE API SHALL maintain an `incidents` table with columns: `id` (UUID, primary key), `project_id` (UUID), `trace_id` (UUID), `status` (text), `trigger` (`exception`, `http_5xx` or `invariant_violation`), `invariant_id` (text, nullable), `opened_at` (UTC timestamp), `last_seen_at` (UTC timestamp), with a unique constraint on `(project_id, trace_id)` and a composite foreign key `(project_id, trace_id) → traces(project_id, id)`.
2. WHEN an Incident_Trigger is ingested for a Trace that has no Incident, THE API SHALL create one Incident with `status = 'OPEN'`, `trigger` set to the trigger of the earliest-ingested Incident_Trigger (lowest `sequence` within one batch), and `opened_at` and `last_seen_at` from the Clock.
3. WHEN the opening trigger is an `invariant_violation` Event, THE API SHALL set `invariant_id` from the Event's `safe_payload.invariant_id`.
4. WHEN an Incident_Trigger is ingested for a Trace that already has an Incident, THE API SHALL update `last_seen_at` and keep `trigger` unchanged, without creating a second Incident.
5. WHEN a Trace's events contain no Incident_Trigger, THE API SHALL create no Incident for that Trace; a `request_end` with a 2xx or 4xx `status_code` and no `exception` or `invariant_violation` Event opens no Incident.

---

### Requirement 15: Trace Integrity

**User Story:** As an incident reviewer, I want each trace marked complete or incomplete with the reasons, so that I know whether the evidence is trustworthy regardless of how events arrived.

#### Acceptance Criteria

1. THE API SHALL mark a Trace `complete` only when the Trace has a `request_start` Event at sequence 1, a `request_end` Event, contiguous sequences `1..request_end.sequence`, no Duplicate_Sequence, and every `parent_event_id` resolves to an event of the same Project and Trace.
2. IF any condition in criterion 1 is not met, THEN THE API SHALL mark the Trace `incomplete` and store the matching Anomaly values (`missing_start`, `missing_end`, `sequence_gap`, `duplicate_sequence`, `missing_parent`) in `anomalies`.
3. WHEN a Duplicate_Sequence is received, THE API SHALL store both Events and flag the Trace with `duplicate_sequence`.
4. WHEN a batch touches a Trace, THE API SHALL recompute `completeness` and `anomalies` from all stored events of that Trace in the same transaction.
5. THE API SHALL compute `completeness` and `anomalies` from the stored event set only, so that any arrival order of the same events yields the same `completeness`, `anomalies` and timeline sequence order.
6. WHEN an Out_Of_Order_Event is received, THE API SHALL increment the Trace's `out_of_order_count` and store the Event without reordering stored data.

---

### Requirement 16: Project Isolation

**User Story:** As a platform operator, I want each project's data to be unreachable from other projects, so that one project key cannot read, poison or alter another project's traces.

#### Acceptance Criteria

1. THE API SHALL derive the `project_id` of every ingested row only from the authenticated Project_Key.
2. IF any event in a batch carries a `trace_id` already owned by another Project, THEN THE Collector SHALL return HTTP 409 with error code `trace_conflict`, write nothing from the batch, and include no data of the other Project in the response.
3. IF a `parent_event_id` matches only an event of another Project, THEN THE API SHALL treat the reference as unresolved (`missing_parent`) and link nothing across Projects.
4. THE API SHALL filter every read and write query by the authenticated `project_id`.

---

### Requirement 17: Seeded-Secret Leakage

**User Story:** As a security engineer, I want planted fake secrets to be provably absent from every output, so that redaction gaps are caught before release.

#### Acceptance Criteria

1. WHEN values of the form `SEEDED-SECRET-<n>` are planted in undeclared fields, Forbidden_Keys at any depth, exception messages, request bodies, headers, query strings and cookies of an instrumented request, THE SDK SHALL keep every planted value out of the Event_Queue, sent batches and SDK logs.
2. WHEN a batch containing planted values under Forbidden_Keys at any depth is posted directly to the Collector, THE API SHALL keep every planted value out of stored rows, API responses and API logs.
3. WHEN an invalid batch containing planted values is posted, THE Collector SHALL return a 4xx error body that contains none of the planted values.

---

### Requirement 18: Checkout Characterization and Regression Tests

**User Story:** As a test author, I want separate characterization tests and one shared regression test for the checkout, so that each variant's actual behavior is pinned and the invariant test proves the fix.

#### Acceptance Criteria

1. THE Checkout_Demo test suite SHALL include `test_buggy_characterization`, which passes when the Buggy_App returns HTTP 500, balance Rp 350,000 and zero orders after a failed checkout.
2. THE Checkout_Demo test suite SHALL include `test_fixed_characterization`, which passes when the Fixed_App returns HTTP 500, balance Rp 500,000 and zero orders after a failed checkout.
3. THE Checkout_Demo test suite SHALL include one Regression_Test `test_failed_checkout_keeps_balance`, identical for both variants, asserting HTTP 500, balance Rp 500,000 and zero orders.
4. WHEN the Regression_Test runs against the Buggy_App, THE Regression_Test SHALL fail with an `AssertionError` on the balance assertion.
5. WHEN the Regression_Test runs against the Fixed_App, THE Regression_Test SHALL pass.
6. THE Checkout_Demo test suite SHALL run each characterization test and the Regression_Test 5 times per variant with identical outcomes on every run.

Note: the later replay spec classifies any other failure, exception or timeout of the Regression_Test as `INCONCLUSIVE`; that classification is out of scope here.

---

## Correctness Properties

The following properties must never be violated. Property tests use Hypothesis (`max_examples=200` in CI, 50 locally).

### CP-1: Redaction Completeness (prop_redaction_complete)

For any nested dict/list payload, after the Redaction_Module runs in the SDK and in the API, no Forbidden_Key remains at any depth.

- Covers: Requirement 9, Requirement 10, Requirement 17.
- Test approach: property-based — generate nested payloads with Forbidden_Keys (including case, `-`, `.` and space variants) at random depths up to 16.

### CP-2: Redaction Preserves Safe Keys (prop_redaction_preserves_safe)

For any payload, the Redaction_Module neither removes nor changes any key that is not a Forbidden_Key, nor that key's value apart from Forbidden_Keys nested within it.

- Covers: Requirement 9, Requirement 10.
- Test approach: property-based — compare the input with Forbidden_Keys stripped by a reference model against the module output.

### CP-3: Safe-Field Schema Enforcement (prop_safe_field_schema)

For any Safe_Field_Schema and any payload, the enqueued Event contains only declared fields of the declared type for a declared operation; every declared field absent or wrongly typed appears in `missing_fields`; undeclared operations enqueue nothing and increment the Drop_Counter.

- Covers: Requirement 5, Requirement 7.
- Test approach: property-based — generate schemas and payloads, inspect the Event_Queue.

### CP-4: Deduplication Idempotence (prop_no_duplicate_storage)

For any set of events submitted any number of times in any batching, exactly one row exists per `(project_id, event_id)`, and the stored row equals the first accepted copy.

- Covers: Requirement 12.
- Test approach: property-based against PostgreSQL.

### CP-5: Arrival-Order Independence (prop_timeline_order_independent)

For any permutation and batching of the same events of one Trace, the timeline sequence order, `completeness` and `anomalies` are identical (`out_of_order_count` is excluded because it measures arrival order).

- Covers: Requirement 13, Requirement 15.
- Test approach: property-based — shuffle and split events into batches.

### CP-6: Completeness Exactness (prop_completeness_exact)

A Trace is `complete` if and only if it has `request_start` at sequence 1, a `request_end`, contiguous sequences `1..request_end.sequence`, no Duplicate_Sequence and no unresolved `parent_event_id`; otherwise `anomalies` lists exactly the violated conditions.

- Covers: Requirement 15.
- Test approach: property-based — compare against a reference model over generated event sets with gaps, duplicates, missing ends and dangling parents.

### CP-7: Sequence Monotonicity (prop_sequence_monotonic)

For any mix of Middleware Events and hook calls within one request, including concurrent requests, the sequences of each `trace_id` are exactly `1..N`.

- Covers: Requirement 4, Requirement 6.
- Test approach: property-based — generate hook call lists across concurrent requests.

### CP-8: Project Isolation (prop_project_isolation)

For any interleaving of two Projects' batches, no row of one Project references or alters a row of the other; a shared `trace_id` yields HTTP 409 `trace_conflict` with nothing written.

- Covers: Requirement 11, Requirement 13, Requirement 16.
- Test approach: property-based against PostgreSQL, plus an example test that the composite foreign key rejects a cross-project insert.

### CP-9: SDK Non-Interference (invariant_sdk_does_not_alter_response)

Under any SDK failure (hook exception, queue overflow, sender error, Middleware instrumentation error), the status code, headers and body equal those of the uninstrumented app, and an unhandled exception is re-raised as the same object.

- Covers: Requirement 4, Requirement 5, Requirement 8.
- Test approach: example-based — inject each failure and compare with the uninstrumented app.

### CP-10: Incident Trigger Correctness (prop_incident_trigger)

For any set of events for one Trace, exactly one Incident exists if the set contains at least one Incident_Trigger, and no Incident exists otherwise, regardless of how many triggers or batches arrive.

- Covers: Requirement 1, Requirement 14.
- Test approach: property-based over generated event sets, plus example tests for handled 500, unhandled exception, invariant violation and HTTP 200.

### CP-11: Checkout Characterization and Regression (invariant_checkout_balance)

With `fail_order_insert` enabled, the Buggy_App leaves balance Rp 350,000 and zero orders, the Fixed_App leaves balance Rp 500,000 and zero orders, both return HTTP 500, and the Regression_Test fails on the balance assertion for the Buggy_App and passes for the Fixed_App, on each of 5 repeats.

- Covers: Requirement 1, Requirement 2, Requirement 3, Requirement 18.
- Test approach: example-based with 5 deterministic repeats per variant.
