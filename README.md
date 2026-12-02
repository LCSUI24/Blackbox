# BlackBox

**Rewind. Reproduce. Repair.** BlackBox records what a FastAPI request did to
business state (balance before and after, orders created) and turns a recorded
failure into a reproducible test. This repository currently contains the first
vertical slice: a Python SDK (`packages/blackbox-sdk`), an ingestion API
(`services/api`, FastAPI + PostgreSQL) and a bundled checkout demo
(`examples/checkout-demo`) with a buggy and a fixed variant. A checkout that
fails after debiting returns HTTP 500 and opens an incident.

## Prerequisites

- Python 3.12
- Docker with Compose v2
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

## Run the stack with Docker Compose

1. Create `.env` from `.env.example` (`.env` is gitignored):
   - generate a project key: `cd services/api; ..\..\.venv\Scripts\python -m api.keys new`
   - put the same key in `BLACKBOX_BOOTSTRAP_PROJECT_KEY` and `SDK_PROJECT_KEY`
   - choose a random `BLACKBOX_DB_PASSWORD` and use the same password in
     `BLACKBOX_DATABASE_URL` (`postgresql+asyncpg://blackbox:<password>@db:5432/blackbox`)
2. Start it:

   ```powershell
   docker compose build
   docker compose up -d
   ```

   The API listens on `http://localhost:8000` (docs at `/docs`), the demo on
   `http://localhost:8001`. The database publishes no port; inspect it with
   `docker compose exec db psql -U blackbox -d blackbox`.
3. Try a checkout:

   ```powershell
   Invoke-RestMethod http://localhost:8001/checkout -Method Post -ContentType application/json `
     -Body '{"user_id":"00000000-0000-0000-0000-000000000001","amount":150000}'
   ```

4. Stop and delete local data: `docker compose down -v`.

Compose gives shell environment variables priority over `.env`. If your shell
has `BLACKBOX_DATABASE_URL` set (for example to the test DB), remove it first
(`Remove-Item env:BLACKBOX_DATABASE_URL`) or the API will connect to the wrong
database and exit.

### Environment variables

| Variable | Used by | Purpose |
|---|---|---|
| `BLACKBOX_DB_PASSWORD` | db | Postgres password |
| `BLACKBOX_DATABASE_URL` | api | Async SQLAlchemy URL of the platform DB |
| `BLACKBOX_BOOTSTRAP_PROJECT_NAME` | api | Project upserted at startup |
| `BLACKBOX_BOOTSTRAP_PROJECT_KEY` | api | `bbk_` key of that project (stored only as SHA-256) |
| `BLACKBOX_RETENTION_ENABLED`, `BLACKBOX_RETENTION_INTERVAL_S` | api | Hourly purge of traces idle for more than 7 days |
| `SDK_COLLECTOR_URL`, `SDK_PROJECT_KEY` | checkout-demo | Where and how the SDK sends events |
| `CHECKOUT_VARIANT` | checkout-demo | `buggy` or `fixed` |

## Current scope

Only the `capture-and-ingestion` spec is implemented: SDK middleware and hooks,
safe-field schemas and redaction, authenticated batch ingestion with
deduplication and limits, trace completeness, incident detection (handled 5xx,
unhandled exceptions, invariant violations) and retention. The dashboard, AI
hypothesis, test generator and replay sandbox come in later specs.

## Known limitations

- The demo's order-insert failure (`failure.fail_order_insert`) can only be
  switched on in-process (tests). There is deliberately no HTTP toggle, so a
  checkout through the running stack always succeeds; the 500 path is covered
  by the test suite or by posting events to the API directly.
- The rate limiter is in-process, so limits apply per API replica.
- The demo SQLite DB lives inside the demo container and resets when it is recreated.
- Demo video and Devpost links: not yet available.
