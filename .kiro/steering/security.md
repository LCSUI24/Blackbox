---
inclusion: always
---

# BlackBox — Security Steering

## Threat model summary

| Threat | Control |
|---|---|
| Credential leakage in captured events | Explicit safe-field schemas; recursive forbidden-key redaction in SDK and API |
| Secrets echoed by errors or logs | Error bodies and logs carry field paths and reasons, never input values |
| Prompt injection in captured text | Captured text is data, never instructions or code |
| Cross-project access | Composite `project_id` keys and FKs, plus app-level checks; client `project_id` rejected |
| Unauthorized provisioning | No public project-creation endpoint; local bootstrap from env only |
| Arbitrary execution via replay | Bundled code versions and reviewed templates only; sandbox runs no inbox code |
| Replay side effects | Sandbox has no network, no DB credentials, no Docker socket |
| Public abuse | Per-project rate limits, payload limits, synthetic data only |
| Telemetry backpressure | SDK drops and counts; never blocks the request |

## Redaction (both SDK and API, same module)

1. **Safe-field schemas (SDK).** Each operation passed to `record_event` or
   `capture_state` must be declared in config as `{field: type}`. Fields
   not declared are dropped. Undeclared operations are dropped and counted.
   Values with the wrong type are dropped.
2. **Recursive forbidden-key redaction (SDK and API).** Any key at any depth,
   inside dicts or lists, is removed if its normalized name (lowercase,
   `-`, `.` and spaces become `_`) equals one of these words or ends with
   `_` plus one of them: `password`, `passwd`, `secret`, `token`, `key`,
   `authorization`, `auth`, `cookie`, `session`, `credential`,
   `credentials`, `credit_card`, `card_number`, `cvv`, `ssn`, `pin`. This
   covers `api_key`, `access_token`, `db_password` and similar. Removals are
   logged as a count only.
3. **Exceptions.** By default the SDK sends only the exception class name
   and the source location of the frame that raised (file path relative to
   the app root, function name, line number). It never sends
   `str(exc)`, arguments, locals or full tracebacks. Opt-in to messages is
   P1, not P0.
4. **Never captured by default:** request and response bodies, query
   strings, headers, cookies, client IP, user agent.
5. **API.** Runs step 2 again on every event before persistence. Raw input
   is never logged. Pydantic validation errors are reduced to
   `{event_index, field, reason}` without `input` or `ctx`.
6. **AI input** (later spec) reads only stored, already-redacted payloads.

## Authentication and authorization

- Project keys are 256-bit random tokens with the prefix `bbk_`, shown once.
- The server stores `SHA-256(key)` and looks it up by the hash with a
  constant-time compare. Plaintext keys are never stored or logged.
- Keys are sent as `Authorization: Bearer <key>`. HTTPS is required
  outside local Compose.
- Provisioning: the API upserts one project at startup from
  `BLACKBOX_BOOTSTRAP_PROJECT_NAME` and `BLACKBOX_BOOTSTRAP_PROJECT_KEY`.
  There is no public endpoint for creating projects.
- Reads use a separate per-project read key (`bbr_`, stored as SHA-256 in `projects.read_key_hash`), documented as the "dashboard key". It permits reads and the bounded actions of incident-to-verification (analysis, test generation, verify), and cannot ingest; an ingestion key cannot read or run those actions. The dashboard holds the read key in server-only env and never sends any key to the browser.
- Ownership: every query filters by the authenticated `project_id`.
  Composite foreign keys make cross-project references impossible at the
  database level as well.
- `POST /demo/trigger` (checkout-demo, enabled only by `CHECKOUT_DEMO_ENABLED=true`) creates a fresh synthetic demo user per session in the demo SQLite, writes telemetry through the normal SDK and collector, and
  cannot read other projects' data.

## Limits

| Limit | Value |
|---|---|
| Request body | 1 MiB (413 above that) |
| Events per batch | 1–100 |
| Serialized `payload` per event | 32 KiB |
| Payload nesting depth | 16 |
| `operation` length | 128 chars |
| Ingestion rate | 60 batches/min per project (429 with `Retry-After`) |
| Telemetry retention | 7 days; an hourly task in the API hard-deletes traces (with their events and incidents) whose last event is older than 7 days |
| AI calls per project per 24 h | 50 (then rule fallback) |
| Replay jobs per project per 24 h | 20 |
| `POST /demo/trigger` per client IP per hour (dashboard BFF) | 20 (configurable) |

shortcut: the rate limiter is in-process, so it is per API replica. That is
fine for a single-replica demo; move it to PostgreSQL if the API scales out.

## Replay isolation

- **replay-orchestrator** has DB credentials and the internal network. It
  has no Docker socket and runs no test code.
- **replay-sandbox** uses `network_mode: none` and runs as a non-root user
  (UID ≥ 1000). Its root filesystem and code are read-only, with tmpfs
  scratch. Limits: 256 MB RAM, 0.5 CPU, 30 s per run. It has no DB
  credentials, no platform env vars and no Docker socket.
- Communication is through files only: the sandbox mounts the
  `replay-inbox` volume read-only and `replay-outbox` read-write. A job
  spec is data (version enum, template id, fixture JSON, hashes). The
  sandbox renders the test from its own bundled template and refuses to run
  if the hashes differ.
- Allowed code versions: `buggy`, `fixed` (bundled into the sandbox image).
  Any other value is rejected with 422 before a job is created.
- If isolation cannot be verified on the host, public execution is
  disabled and recorded evidence is shown, labeled as recorded.
- The runner fails closed (`--require-isolation`): any non-image environment
  variable, credential-shaped value, extra mount, network interface, root user,
  writable `/app` or secret file makes it answer `isolation_failed` without
  running. Coolify deploys with Raw Compose (`docker-compose.coolify.yml`)
  because its normal mode injects every project variable into every service.

## Secrets management

- All secrets come from env vars listed in `.env.example` with placeholder
  values. `.env` is gitignored.
- In Coolify, secrets are set in the environment panel.
- Secrets never appear in logs, responses, error messages, prompts, AI
  input or generated artifacts.

## Fixture data

Synthetic only. `seed_user(balance=500_000)` creates the fixed UUID
`00000000-0000-0000-0000-000000000001`. No production data is ever read.

## Security test gates (block release if any fail)

1. Seeded-secret leakage: secrets planted in payloads, nested payloads,
   exception messages, request bodies, headers and query strings never
   appear in stored events, API responses, validation errors or captured
   logs.
2. Cross-project isolation: project B cannot attach events to project A's
   traces or reference A's events, and A's rows are unchanged.
3. Replay sandbox cannot reach any network host.
4. Replay sandbox environment and filesystem contain no platform DB
   credentials and no Docker socket.
5. The replay API accepts no arbitrary command, path or code version.
6. AI adapter input contains no forbidden keys.