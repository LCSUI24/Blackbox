---
inclusion: always
---

# BlackBox — Repository Structure and Conventions

## Monorepo layout

```
blackbox/
├── .kiro/
│   ├── steering/          # product, tech, structure, security, testing
│   ├── specs/             # capture-and-ingestion, incident-explorer,
│   │                      # incident-to-test, replay-and-verification,
│   │                      # security-and-release
│   └── hooks/             # lint/test hooks on relevant edits
├── apps/
│   └── dashboard/         # Next.js (current stable), TypeScript, Tailwind
├── services/
│   ├── api/               # FastAPI collector + incident + test + job API
│   └── replay/
│       ├── orchestrator/  # polls replay_jobs, writes job specs (has DB creds)
│       └── sandbox/       # runs bundled tests, no network, no creds
├── packages/
│   └── blackbox-sdk/      # Python instrumentation SDK
├── examples/
│   └── checkout-demo/     # Bundled FastAPI demo app (buggy + fixed)
├── tests/
│   ├── unit/
│   ├── property/
│   ├── integration/
│   ├── e2e/
│   └── security/
├── docs/
│   ├── PRD.md
│   └── kiro-usage.md
├── .github/
│   └── workflows/
│       └── ci.yml
├── docker-compose.yml
├── .env.example
├── README.md
└── LICENSE                # MIT
```

## Package responsibilities

| Package/Service | Language | Owns |
|---|---|---|
| `packages/blackbox-sdk` | Python 3.12 | Middleware, hooks, queue, batch sender, shared `blackbox.redaction` (also imported by the API) |
| `services/api` | Python 3.12 | Ingestion, incidents, analysis, generator, job queue |
| `services/replay/orchestrator` | Python 3.12 | Job polling, job spec files, result write-back |
| `services/replay/sandbox` | Python 3.12 | Template render, hash check, fixture reset, pytest run |
| `apps/dashboard` | TypeScript/Next.js | All UI; no business logic |
| `examples/checkout-demo` | Python 3.12 | Buggy + fixed FastAPI app, SQLite DB |
| `tests/` | Python + Playwright | Integration, E2E, Hypothesis |

## Python conventions
- **Formatter:** `ruff format` (line length 88).
- **Linter:** `ruff check` rules: `E`, `F`, `I`, `N`, `UP`, `S`, `B`.
- **Type checking:** `mypy --strict` for SDK and API; relaxed for scripts.
- **Imports:** absolute within a package; no relative imports across packages.
- **Models:** Pydantic v2 `BaseModel`; no dataclasses for API schemas.
- **Async:** `async`/`await` throughout the API; SDK queue is sync-safe.
- **Environment access:** only through a dedicated `config.py` using
  `pydantic-settings`; no bare `os.environ` calls in business logic.
- **Secrets:** never in code, never logged; always from env vars.

## TypeScript/Next.js conventions
- `strict: true` in `tsconfig.json`.
- Component files: PascalCase. Utility files: camelCase.
- No `any`; use `unknown` and narrow.
- Tailwind only for styling; no inline `style=` props.
- API calls go through a typed `api/client.ts`; no ad-hoc `fetch` in
  components.

## Naming conventions
- DB tables: `snake_case` plural (`replay_jobs`, `test_artifacts`).
- Python modules: `snake_case`. Classes: `PascalCase`.
- REST resources: `kebab-case` plural nouns.
- Env vars: `SCREAMING_SNAKE_CASE`, prefixed `BLACKBOX_` (platform) or
  `SDK_` (SDK-specific).

## Git conventions
- Branch: `feat/<spec>/<short-desc>`, `fix/<desc>`, `chore/<desc>`.
- Commits: conventional commits (`feat:`, `fix:`, `test:`, `chore:`).
- Never commit: `.env`, real captured event data, database dumps, private keys.
- Always commit: `.kiro/` artifacts (steering, specs, hooks).
- PR squash-merge to `main`; no force-push to `main`.

## docker-compose.yml services

Services are added to Compose only when their code exists, so an
unfinished service never blocks `docker compose up`.

| Service | Added by spec | External port | Network | Notes |
|---|---|---|---|---|
| `db` | capture-and-ingestion | none | `internal` | `postgres:16-alpine`, named volume |
| `api` | capture-and-ingestion | none (local override: 127.0.0.1:8000) | `internal` + `public` | runs `alembic upgrade head` on start in dev |
| `checkout-demo` | capture-and-ingestion | none (internal only since incident-explorer) | `internal` | `CHECKOUT_VARIANT=buggy\|fixed`, `CHECKOUT_DEMO_ENABLED=true` in Compose |
| `dashboard` | incident-explorer | via reverse proxy only (local override: 127.0.0.1:3000) | `internal` + `public` | Node 24 alpine, non-root; holds the read key server-side only |
| `replay-orchestrator` | replay-and-verification | none | `internal` | DB creds, no Docker socket |
| `replay-sandbox` | replay-and-verification | none | `network_mode: none` | no creds, read-only, tmpfs |

No service mounts `/var/run/docker.sock`.
## Alembic migrations
- Located in `services/api/alembic/`.
- One migration per schema change; never edit existing migrations.
- Run automatically on `api` container startup in dev; manual `upgrade head`
  in production via Coolify deploy hook.

## Documentation rules
- Every public SDK function has a docstring with parameter and return types.
- Tests live in the same task as the code they cover (see testing.md).
- `docs/kiro-usage.md` updated after each significant Kiro session: record
  prompt used, decision made, artifact produced, and observed outcome.
- README must include: one-command local setup, env var table, links to demo
  video and Devpost submission.
