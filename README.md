# BlackBox

**Rewind. Reproduce. Repair.** BlackBox records what a FastAPI request did to
business state (balance before and after, orders created) and turns a recorded
failure into a reproducible test. This repository contains a Python SDK
(`packages/blackbox-sdk`), an ingestion and read API (`services/api`, FastAPI +
PostgreSQL), a bundled checkout demo (`examples/checkout-demo`) with a buggy
and a fixed variant, and a read-only dashboard (`apps/dashboard`, Next.js). A
checkout that fails after debiting returns HTTP 500 and opens an incident.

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
2. Start everything with one command:

   ```powershell
   docker compose up -d --build
   ```

   Four services start: `db`, `api`, `checkout-demo` and `dashboard`. The
   dashboard is on `http://localhost:3000` and the API on
   `http://localhost:8000` (docs at `/docs`). `db` and `checkout-demo`
   publish no port; the demo is reachable only through the dashboard. Inspect
   the database with `docker compose exec db psql -U blackbox -d blackbox`.
3. Open `http://localhost:3000/demo`, pick a scenario (success or failure) and
   a variant (buggy or fixed), and trigger a checkout. The page waits for the
   trace and links to the trace or incident.
4. Stop and delete local data: `docker compose down -v`.

Compose gives shell environment variables priority over `.env`. If your shell
has any variable from `.env` set (for example `BLACKBOX_DATABASE_URL` pointing
at the test DB), remove it first (`Remove-Item env:BLACKBOX_DATABASE_URL`) or
the services get the wrong value; the API then connects to the wrong database
and exits.

## Dashboard

The dashboard is read-only: overview, incident list and detail, trace
timeline with state snapshots, and the checkout demo page. Its server code
holds the read key and calls the API; the browser never receives any key.

**The dashboard has no user authentication.** `DASHBOARD_MODE` selects how it
may be exposed:

- `public-demo` (default, and fixed in Compose): the dashboard serves data only
  if the read key belongs to a project marked `is_demo`
  (`BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO=true`); otherwise every page and route
  returns 503. Compose bootstraps the synthetic `blackbox-demo` project.
- `private`: serves any project's data. Deploy it only behind reverse-proxy
  authentication or Coolify basic auth.

The demo page calls `POST /demo/trigger` on the internal checkout service,
rate limited to 20 triggers per client IP per hour. Each trigger creates a
fresh synthetic demo user; the failure scenario forces the order-insert
failure for that one request only.

The `fixed` variant only shows the corrected code path (the balance after a
failure stays at 500,000). It is not fix verification: the regression-based
VERIFIED before/after proof comes in a later spec.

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
| `SDK_COLLECTOR_URL`, `SDK_PROJECT_KEY` | checkout-demo | Where and how the SDK sends events |
| `CHECKOUT_VARIANT` | checkout-demo | Default variant, `buggy` or `fixed` |
| `CHECKOUT_DEMO_ENABLED` | checkout-demo | Mounts `/demo/trigger` and `/demo/reset` (Compose sets `true`) |
| `DASHBOARD_MODE` | dashboard | `public-demo` or `private` (see Dashboard) |
| `DASHBOARD_API_URL` | dashboard | API base URL (Compose: `http://api:8000`) |
| `DASHBOARD_API_READ_KEY` | dashboard | Server-side read key; equals `BLACKBOX_BOOTSTRAP_READ_KEY` |
| `DASHBOARD_DEMO_URL` | dashboard | Checkout demo base URL (Compose: `http://checkout-demo:8001`) |
| `DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR` | dashboard | Demo triggers per client IP per hour (default 20) |
| `DASHBOARD_TRUST_PROXY` | dashboard | `true` only behind exactly one trusted reverse proxy; then the client IP comes from `X-Forwarded-For` |

## Current scope

Implemented specs: `capture-and-ingestion` (SDK middleware and hooks,
safe-field schemas and redaction, authenticated batch ingestion with
deduplication and limits, trace completeness, incident detection, retention)
and `incident-explorer` (read API with a separate read key, dashboard, demo
trigger). Incident list filters, search, a trace list and further polish are
deferred. AI hypothesis, test generator and replay sandbox come in later specs.

## Known limitations

- The dashboard has no user authentication (see Dashboard).
- Detail pages for an unknown incident or trace show the not-found page but
  return HTTP 200, because the response starts streaming before the lookup
  finishes.
- Rate limiters in the API and the dashboard are in-process, so limits apply
  per replica.
- The demo SQLite DB lives inside the demo container and resets when it is recreated.
- Demo video and Devpost links: not yet available.
