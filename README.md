# BlackBox [DEMO]

**Rewind. Reproduce. Repair.** BlackBox records what a FastAPI request did to
business state (balance before and after, orders created) and turns a recorded
failure into a reproducible test. This repository contains a Python SDK
(`packages/blackbox-sdk`), an ingestion and read API (`services/api`, FastAPI +
PostgreSQL), a bundled checkout demo (`examples/checkout-demo`) with a buggy
and a fixed variant, a dashboard (`apps/dashboard`, Next.js) and a
network-less replay sandbox. A checkout that fails after debiting returns HTTP
500 and opens an incident; the dashboard turns that incident into a generated
regression test and runs it against both variants.

## Prerequisites

- Python 3.12
- Docker with Compose v2
- Node.js 24 (only to run the dashboard tests outside Docker)
- Windows PowerShell commands are shown; on Linux/macOS use `.venv/bin/...`.

## Local setup

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install pytest hypothesis ruff mypy -e packages/blackbox-sdk -e services/api
```

## Tests

The tests need a throwaway PostgreSQL 16 on port 55432 with three databases
(integration, property and security tests each use their own):

```powershell
docker run -d --name blackbox-test-pg -p 55432:5432 `
  -e POSTGRES_USER=blackbox -e POSTGRES_PASSWORD=blackbox_test -e POSTGRES_DB=blackbox_test `
  postgres:16-alpine
docker exec blackbox-test-pg createdb -U blackbox blackbox_test_prop
docker exec blackbox-test-pg createdb -U blackbox blackbox_test_sec
# later runs: docker start blackbox-test-pg
```

Run everything (Hypothesis default profile, 50 examples):

```powershell
.venv\Scripts\python -m pytest -q
```

CI profile (200 examples per property, about 10 minutes):

```powershell
$env:HYPOTHESIS_PROFILE='ci'; .venv\Scripts\python -m pytest tests/property -q; Remove-Item env:HYPOTHESIS_PROFILE
```

Lint and types:

```powershell
.venv\Scripts\ruff check .
.venv\Scripts\ruff format --check .
.venv\Scripts\mypy
```

### Checkout regression test per variant

`test_failed_checkout_keeps_balance` fails on `buggy` (balance 350000 instead
of 500000) and passes on `fixed`. Run it directly from the demo directory:

```powershell
cd examples/checkout-demo
$env:CHECKOUT_VARIANT='buggy'; ..\..\.venv\Scripts\python -m pytest regression -q   # 1 failed
$env:CHECKOUT_VARIANT='fixed'; ..\..\.venv\Scripts\python -m pytest regression -q   # 1 passed
```

`tests/unit/test_regression_outcome.py` runs both variants 5 times each.

### Dashboard tests

```powershell
cd apps/dashboard
npm ci
npm run typecheck; npm run lint
npm test                          # Vitest unit and property tests
npx playwright install chromium   # once
npm run e2e                       # Playwright, against a running Compose stack
```

`npm run e2e` starts no server; it targets `http://localhost:3000` (override
with `E2E_BASE_URL`).

## Run the stack with Docker Compose

1. Create `.env` from `.env.example` (`.env` is gitignored). Generate keys from
   `services/api`:

   ```powershell
   cd services/api
   ..\..\.venv\Scripts\python -m api.keys new        # ingestion key (bbk_)
   ..\..\.venv\Scripts\python -m api.keys new-read   # read key (bbr_)
   ```

   - put the `bbk_` key in `BLACKBOX_BOOTSTRAP_PROJECT_KEY` and `SDK_PROJECT_KEY`
   - put the `bbr_` key in `BLACKBOX_BOOTSTRAP_READ_KEY` and `DASHBOARD_API_READ_KEY`
   - choose a random `BLACKBOX_DB_PASSWORD` and use the same password in
     `BLACKBOX_DATABASE_URL` (`postgresql+asyncpg://blackbox:<password>@db:5432/blackbox`)
   - set `BLACKBOX_REPLAY_ENABLED=true` to run "Reproduce & verify" locally (Compose
     defaults it to `false`)
2. Start everything with one command:

   ```powershell
   docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --build
   ```

   Five services start: `db`, `api`, `checkout-demo`, `replay-sandbox` and
   `dashboard`. `docker-compose.yml` publishes no host port at all;
   `docker-compose.local.yml` (local only, never deployed) adds loopback-only
   ports, so the dashboard is on `http://localhost:3000` and the API on
   `http://localhost:8000` (docs at `/docs`) from this machine only. Host-based
   tests and Playwright use those ports. `db` and `checkout-demo` publish no
   port even locally; the demo is reachable only through the dashboard.
   `replay-sandbox` has no network at all. Rebuild `checkout-demo` and
   `replay-sandbox` together (`--build` does both): they share one image, and
   a stale sandbox image yields `hash_mismatch`. Inspect
   the database with `docker compose exec db psql -U blackbox -d blackbox`.
3. Open `http://localhost:3000/demo`, pick a scenario (success or failure) and
   a variant (buggy or fixed), and trigger a checkout. The page waits for the
   trace and links to the trace or incident.
4. Stop and delete local data: `docker compose down -v`.

## Deploy on Coolify

Production uses `docker-compose.yml` alone. No service publishes a host port;
only Coolify's reverse proxy reaches the dashboard.

1. New Resource -> Docker Compose; this repository, branch `main`, Compose file
   `/docker-compose.yml`. Do not add `docker-compose.local.yml`.
2. In the environment panel set the variables marked required in
   `.env.example` with fresh values (new `bbk_`/`bbr_` keys, a new database
   password), plus `DASHBOARD_TRUST_PROXY=true` and, for AI analysis, the three
   `BLACKBOX_LLM_*` variables. Leave `BLACKBOX_REPLAY_ENABLED` unset (`false`).
3. Assign a domain only to the `dashboard` service, port `3000`, HTTPS. Give
   `api`, `db`, `checkout-demo` and `replay-sandbox` no domain. The SDK and the
   dashboard reach the API at `api:8000` on the internal network.
4. Deploy. The API runs `alembic upgrade head` on start.
5. Check: `https://<domain>/demo` works, and the server's own ports 8000, 3000,
   5432 and 8001 are not reachable from outside (only Traefik's 80/443 are).
6. Enable `BLACKBOX_REPLAY_ENABLED=true` only after
   `tests/e2e/test_compose_isolation.py` passes against that host's stack.

Compose gives shell environment variables priority over `.env`. If your shell
has any variable from `.env` set (for example `BLACKBOX_DATABASE_URL` pointing
at the test DB), remove it first (`Remove-Item env:BLACKBOX_DATABASE_URL`) or
the services get the wrong value; the API then connects to the wrong database
and exits.

## Dashboard

The dashboard shows an overview, incident list and detail, trace timeline
with state snapshots, the checkout demo page, and the investigation panel on
each incident. Its server code holds the dashboard key (the `bbr_` read key)
and calls the API; the browser never receives any key. The dashboard key
permits reads and the bounded investigation actions below (analysis, test
generation, verify). It cannot ingest, and the ingestion key (`bbk_`) cannot
read or run these actions.

**The dashboard has no user authentication.** `DASHBOARD_MODE` selects how it
may be exposed:

- `public-demo` (default, and fixed in Compose): the dashboard serves data only
  if the read key belongs to a project marked `is_demo`
  (`BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true`); otherwise every page and route
  returns 503. Compose bootstraps the synthetic `blackbox-demo` project. The
  investigation action routes keep this guard, so a public dashboard serves
  only the synthetic demo project and its synthetic data.
- `private`: serves any project's data. Deploy it only behind reverse-proxy
  authentication or Coolify basic auth.

The demo page calls `POST /demo/trigger` on the internal checkout service,
rate limited to 20 triggers per client IP per hour. Each trigger creates a
fresh synthetic demo user; the failure scenario forces the order-insert
failure for that one request only.

The `fixed` variant only shows the corrected code path (the balance after a
failure stays at 500,000). Fix verification is the investigation workflow
below, which always runs the test against both bundled variants.

### Investigation workflow

On an incident page from a `buggy` failed checkout:

1. **Analyze incident** (`POST /api/v1/incidents/{id}/analysis`). Stores a
   hypothesis with evidence event ids, confidence, missing context and an
   advisory suggested fix that is never applied. The source is "AI" when an
   LLM is configured and its output is valid, otherwise "Rule-based
   fallback".
2. **Approve the invariant** `failed_checkout_keeps_balance` ("a failed
   checkout leaves balance and order count unchanged"). Generation is
   disabled until you approve.
3. **Generate test** (`POST /api/v1/incidents/{id}/tests`). Renders one
   reviewed pytest template with three integers from the recorded
   `checkout` state snapshot and shows the code with its `test_hash` and
   `fixture_hash`. `GET /api/v1/tests/{id}/export` downloads it.
4. **Reproduce & verify** (`POST /api/v1/tests/{id}/verify`). The API writes
   a data-only job to the `replay-inbox` volume; `replay-sandbox` re-renders
   the test from its own template, checks the hashes and runs it on
   `buggy`, then on `fixed`. Takes up to 90 s.
5. **VERIFIED** only if buggy is `FAIL_EXPECTED` (fails exactly at the
   invariant's expected assertion line), fixed is `PASS`, both runs report
   the artifact's hashes and the requested variant, and both runs report
   identical code fingerprints (`code_sha256`). Any timeout, crash, other failure or hash mismatch gives
   `INCONCLUSIVE`; other outcome pairs give `NOT_VERIFIED`. The verdict
   applies only to this test, fixture and bundled code versions.

Limits of the workflow:

- The fixture is `initial_balance = pre.balance`,
  `amount = pre.balance - post.balance`, `initial_orders = pre.order_count`.
  Inferring `amount` this way is valid only for the supported `checkout_v1`
  scenario, an observed partial debit of a failed checkout. It is not a
  general method for deriving fixtures.
- An incident from the `fixed` variant shows no debit (`amount` would be 0),
  so test generation rejects it with HTTP 422 `insufficient_evidence`.
  Incomplete traces, non-`/checkout` routes and statuses below 500 are
  rejected the same way.
- Verify returns HTTP 503 `replay_disabled` unless `BLACKBOX_REPLAY_ENABLED`
  is `true`; the panel then disables the action and labels any stored run
  "Recorded run". Other limits: 20 verifications per project per 24 h
  (`verification_quota`), one verification at a time per API process
  (`replay_busy`), 50 LLM analyses per project per 24 h (then rules).

### Environment variables

| Variable | Used by | Purpose |
|---|---|---|
| `BLACKBOX_DB_PASSWORD` | db | Postgres password |
| `BLACKBOX_DATABASE_URL` | api | Async SQLAlchemy URL of the platform DB |
| `BLACKBOX_BOOTSTRAP_PROJECT_NAME` | api | Project upserted at startup |
| `BLACKBOX_BOOTSTRAP_PROJECT_KEY` | api | `bbk_` ingestion key of that project (stored only as SHA-256) |
| `BLACKBOX_BOOTSTRAP_READ_KEY` | api | `bbr_` read key of that project (stored only as SHA-256); must differ from the ingestion key |
| `BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO` | api | `true` marks the project as the public demo project (Compose sets it) |
| `BLACKBOX_RETENTION_ENABLED`, `BLACKBOX_RETENTION_INTERVAL_S` | api | Hourly purge of traces idle for more than 7 days |
| `BLACKBOX_REPLAY_ENABLED` | api | `true` allows verify runs in `replay-sandbox`. Default `false` in code, `.env.example` and `docker-compose.yml`; set `true` in your local `.env` to run verify. Enable it on a hosted deployment only after the sandbox isolation checks in `tests/e2e/test_compose_isolation.py` pass there |
| `BLACKBOX_LLM_BASE_URL`, `BLACKBOX_LLM_API_KEY`, `BLACKBOX_LLM_MODEL` | api | Optional OpenAI-compatible chat-completions endpoint for analysis. If any is empty, analysis uses the rule-based fallback |
| `SDK_COLLECTOR_URL`, `SDK_PROJECT_KEY` | checkout-demo | Where and how the SDK sends events |
| `CHECKOUT_VARIANT` | checkout-demo | Default variant, `buggy` or `fixed` |
| `CHECKOUT_DEMO_ENABLED` | checkout-demo | Mounts `/demo/trigger` and `/demo/reset` (Compose sets `true`) |
| `DASHBOARD_MODE` | dashboard | `public-demo` or `private` (see Dashboard) |
| `DASHBOARD_API_URL` | dashboard | API base URL (Compose: `http://api:8000`) |
| `DASHBOARD_API_READ_KEY` | dashboard | Server-side dashboard key (`bbr_` read key); equals `BLACKBOX_BOOTSTRAP_READ_KEY` |
| `DASHBOARD_DEMO_URL` | dashboard | Checkout demo base URL (Compose: `http://checkout-demo:8001`) |
| `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR` | dashboard | Demo triggers per client IP per hour (default 20) |
| `DASHBOARD_TRUST_PROXY` | dashboard | `true` only behind exactly one trusted reverse proxy; then the client IP comes from `X-Forwarded-For` |

`replay-sandbox` gets no environment variables. It runs with
`network_mode: none` as UID 10001, a read-only root with a 64 MiB `/tmp`
tmpfs, 256 MiB memory, 0.5 CPU, 64 pids, all capabilities dropped and no
Docker socket. It mounts `replay-inbox` read-only and `replay-outbox`
read-write; the API mounts them the other way round.

## Business invariants

Rules are data passed to `blackbox.init(invariants=[...])`. On each
`capture_state` call the SDK evaluates the rules registered for that
operation against the redacted snapshot and records one result event per
rule whose `when` holds.

| Reusable (any FastAPI app, any operation) | Adapter-bound (`checkout_v1` only) |
|---|---|
| Rule grammar and `init` validation (`blackbox/invariants.py`) | Fixture derivation (`derive_fixture` per supported invariant) |
| Evaluation in `capture_state`, `inputs=` capture | Templates `TEMPLATE`, `DEBIT_TEMPLATE` and their expected lines (`checkout_v1.TEMPLATES`, `EXPECTED_LINES`) |
| Result events (`invariant_violation` / `invariant_check`) | Sandbox replay and the bundled `buggy`/`fixed` code |
| Incident creation (existing trigger path) | `classify` / `verdict` for the two supported invariants |
| Dashboard invariant evidence callout and labels | Rule-fallback wording beyond the generic violation sentence |

### Rule grammar

A rule is `{"id", "operation", "when"?, "expect"}`:

- `id` matches `[a-z0-9_]{1,128}` and is unique; `operation` must be a key of
  `safe_fields`.
- `when` is an optional list of comparisons that must all hold; `expect` is
  one comparison. A comparison is exactly `{"op", "left", "right"}` with `op`
  one of `==`, `!=`, `<`, `<=`, `>`, `>=`.
- An expression is an integer literal, a field reference `pre.<f>`,
  `post.<f>` or `input.<f>`, or `{"add": [a, b]}` / `{"sub": [a, b]}`.
  Integers only: a referenced field must be declared `"int"` in
  `safe_fields[operation]` (`pre`/`post`) or `safe_fields["<operation>.input"]`
  (`input`). Booleans and floats are rejected.
- Bounds: at most 32 rules (`MAX_RULES`), 8 `when` comparisons per rule
  (`MAX_WHEN`), expression depth 4, and every literal, field value and
  intermediate result within |n| ≤ 2^53 − 1.
- An invalid rule makes `init` raise `ConfigurationError` naming the rule id
  (or list index) and the field path, never a value. Rules are interpreted;
  nothing in them is executed.

Results:

- `PASS` or `VIOLATED` when every reference resolves to an in-range integer.
- `INSUFFICIENT_EVIDENCE` when a reference is missing or not an integer, or
  when `add`/`sub` overflows the bound. A missing value or an overflow is
  never `VIOLATED`.
- No result when a `when` comparison is known to be false.

`VIOLATED` is sent as `domain_event` `invariant_violation`; `PASS` and
`INSUFFICIENT_EVIDENCE` as `invariant_check`, which opens no incident. Each
result carries `invariant_id`, `result`, `expected`, `actual` and `missing`,
and its parent is the snapshot.

Example for a non-checkout app:

```python
blackbox.init(
    ...,
    safe_fields={"reserve_stock": {"stock": "int"}},
    invariants=[
        {
            "id": "stock_never_negative",
            "operation": "reserve_stock",
            "expect": {"op": ">=", "left": "post.stock", "right": 0},
        }
    ],
)
blackbox.capture_state("reserve_stock", pre={"stock": 3}, post={"stock": -1})
# -> invariant_violation {"result": "VIOLATED", "expected": 0, "actual": -1, ...}
```

### Checkout demo rule

The demo declares the input schema and one rule (`examples/checkout-demo/app.py`):

```python
SAFE_FIELDS = {
    "checkout": {"balance": "int", "order_count": "int"},
    "checkout.input": {"amount": "int"},
}
DEBIT_RULE = {  # checkout_debits_once
    "id": "checkout_debits_once",
    "operation": "checkout",
    "when": [
        {
            "op": "==",
            "left": "post.order_count",
            "right": {"add": ["pre.order_count", 1]},
        }
    ],
    "expect": {
        "op": "==",
        "left": "post.balance",
        "right": {"sub": ["pre.balance", "input.amount"]},
    },
}
```

It calls `capture_state("checkout", pre, post, inputs={"amount": ...})`.
Undeclared input fields are never captured.

The `double_charge` scenario of `/demo/trigger` loses the first commit
acknowledgement for one request. The buggy variant retries the debit without
idempotency; the fixed variant reuses one `order_id` and stops if that order
exists. Starting from 500,000 with a 150,000 checkout:

| Variant | HTTP | Orders | Balance | Result |
|---|---|---|---|---|
| buggy | 200 | 1 | 200,000 | `VIOLATED`, incident with trigger `invariant_violation` |
| fixed | 200 | 1 | 350,000 | `PASS`, no incident |

`failed_checkout_keeps_balance` stays template-only and is not a live rule,
so the `failure` scenario still opens an `http_5xx` incident.

### Replay support

Only the two checkout invariants can be replayed: `failed_checkout_keeps_balance`
and `checkout_debits_once`. Incidents from any other invariant can still be
investigated (timeline, state, analysis), but the investigation panel shows
"Replay not supported for this invariant" and disables approval and test
generation.

### Structured vs legacy violations

The API tells them apart by the `result` key:

- SDK rule results always carry `result`. Only a confirmed violation
  (`result` `VIOLATED`, valid `invariant_id`, integer `expected`/`actual` in
  range, empty `missing`) opens an incident. A malformed structured result is
  stored and opens none.
- `report_invariant_violation(invariant_id, details)` never adds `result`;
  its event opens an incident exactly as before.

### Activity window

`GET /api/v1/overview/activity` now counts only records stamped between the
range start and the clock's current time, so records stamped in the future
are excluded.

## Current scope

Implemented specs: `capture-and-ingestion` (SDK middleware and hooks,
safe-field schemas and redaction, authenticated batch ingestion with
deduplication and limits, trace completeness, incident detection, retention),
`incident-explorer` (read API with a separate read key, dashboard, demo
trigger) and `incident-to-verification` (analysis, test generation, replay
sandbox, verdict) and `business-invariant-engine` (declarative rules,
`double_charge` scenario, second checkout template). Incident list filters,
search, a trace list and further polish are deferred. Only the `checkout_v1`
adapter exists, with two replayable invariants.

## Known limitations

- The dashboard has no user authentication (see Dashboard).
- Detail pages for an unknown incident or trace show the not-found page but
  return HTTP 200, because the response starts streaming before the lookup
  finishes.
- Rate limiters in the API and the dashboard, the replay lock and the LLM
  in-flight slot are in-process, so they apply per replica.
- The API and `replay-sandbox` images both run as UID 10001.
- A verify request can hold a dashboard request for up to 95 s.
- Without `BLACKBOX_LLM_*`, analysis is always the rule-based fallback; the
  real-provider path is tested only against a mocked transport.
- The demo SQLite DB lives inside the demo container and resets when it is recreated.
- The API trusts the rule results the SDK reports; it does not re-evaluate
  rules on the server.
- Demo video and Devpost links: not yet available.
