# Kiro usage log

Git has a single commit (2026-11-30, "Initial commit"), so dates below come
from that commit and from file modification times of the artifacts.

| Date | Activity | Artifact | Outcome |
|---|---|---|---|
| 2026-11-30 | Wrote the PRD and created the first spec, `capture-and-ingestion`, in requirements-first mode | `docs/PRD.md`, `.kiro/specs/capture-and-ingestion/` | Requirements, design and task list drafted |
| 2026-12-01 | Created steering docs: product, tech, structure, security, testing, ponytail (simplicity rules); UI skills added as manual-inclusion steering for later dashboard work | `.kiro/steering/*.md` | Every agent session picks up the same constraints |
| 2026-12-02 | Architecture review, then revised steering and the spec's requirements, design and tasks | `.kiro/steering/{product,tech,structure,security,testing}.md`, `.kiro/specs/capture-and-ingestion/{requirements,design,tasks}.md` | Separate replay orchestrator and sandbox, composite `project_id` keys, handled-5xx incident trigger, explicit safe-field schemas |
| 2026-12-02 | Executed tasks 1 to 15 through orchestrated sub-agents; each task wrote its own unit, property or integration tests before the checkpoint | `packages/`, `services/api/`, `examples/checkout-demo/`, `tests/` | 230 tests pass; mypy strict, ruff check and format clean |
| 2026-12-02 | Property test found that a NUL character in a payload or operation caused HTTP 500 (PostgreSQL rejects U+0000) | `services/api/api/schemas/events.py` | API now returns 422 `contains_nul`; the SDK drops string fields containing NUL and lists them in `missing_fields` |
| 2026-12-02 | SDK non-interference tests found that the middleware's trace setup was not guarded, so an SDK failure could break the request | `packages/blackbox-sdk/` | Trace setup wrapped; SDK failures are swallowed and counted |
| 2026-12-02 | Security test found that a bootstrap `IntegrityError` leaked the stored key hash in the error text | `services/api/api/bootstrap.py` | Error replaced by a fixed log message without the hash |
| 2026-12-02 | Final checkpoint: full suite, CI Hypothesis profile, Docker Compose smoke test of SDK → API → DB | `README.md`, this file | Normal checkout gives a complete trace and no incident; a posted handled-500 trace opens one `http_5xx` incident |

### incident-explorer

| Activity | Artifact | Outcome |
|---|---|---|
| Wrote requirements, design and task list for the read API, dashboard and demo trigger | `.kiro/specs/incident-explorer/{requirements,design,tasks}.md` | Spec ready for task execution |
| Revision session: prompted with review findings against the first draft | same spec files | Added a tri-state failure override, `public-demo` mode backed by an `is_demo` project, honest polling with a real 10 s deadline, snapshots derived from events, BFF hardening, fontsource fonts instead of fetched web fonts, Playwright inside `apps/dashboard` |
| Phase 1 (API, migration, demo routes) executed through orchestrated sub-agents | `services/api/`, `examples/checkout-demo/`, `tests/` | Checkpoint: full Python suite 371 passed, 0 failed, 0 skipped; 15 property tests passed at the CI profile |
| Phase 2 (dashboard) executed | `apps/dashboard/` | Checkpoint: `tsc` and ESLint clean, Vitest 87/87, build succeeds with no `DASHBOARD_*` variables set, no key pattern in `.next`; Python unit, integration and security 356 passed, 0 skipped |
| Phase 3 Compose smoke and Playwright demo flow | `docker-compose.yml`, `apps/dashboard/Dockerfile`, `apps/dashboard/e2e/` | 4 services up, `db` and `checkout-demo` publish no port; Playwright demo flow 5/5 runs (15/15 tests) against Compose; DB afterwards held 10 `http_5xx` incidents, 15 complete traces, 45 events |
| Final E2E (no-keys, escaping) and security gates | `apps/dashboard/e2e/`, `tests/security/` | See final checkpoint |

Issues found and fixed during execution:

| Issue | Fix |
|---|---|
| A stale `BLACKBOX_TEST_DATABASE_URL` in the shell made integration tests skip instead of pass | Test runs set the env explicitly; checkpoints require 0 skipped |
| The root `.gitignore` rule `lib/` hid `apps/dashboard/lib` | Negation rule added |
| Next.js picked the repo-root lockfile as workspace root and skipped standalone output | `outputFileTracingRoot` and `turbopack.root` set in `next.config.ts` |
| Parallel tasks both edited `tests/_read_endpoints.py` | Consolidated into one version |
| A capture-and-ingestion file (`test_vertical_slice.py`) was refactored, against Req 22.8 | Reverted at the checkpoint |
| Dashboard Docker build failed with npm `EIDLETIMEOUT`/`ECONNRESET` | npm retries and a BuildKit cache mount in the Dockerfile; the second attempt built |

## Decisions

| Decision | Reason |
|---|---|
| SDK reads its config with the standard library, not `pydantic-settings` | Keeps the SDK's only runtime dependency `httpx` |
| Project keys hashed with SHA-256, not bcrypt | Keys are 256-bit random tokens; bcrypt targets low-entropy passwords and adds about 250 ms per batch |
| `ended_at` added to migration `0001` instead of a new migration | No deployment existed yet, so editing the first migration broke nothing |
| Separate test databases (`blackbox_test`, `blackbox_test_prop`, `blackbox_test_sec`) | Integration, property and security suites can run in parallel without truncating each other's tables |
| Separate read key (`bbr_`) plus `is_demo` on projects, added in migration `0002` | A read key cannot ingest and an ingestion key cannot read; the public dashboard can prove it serves only the demo project |
| Demo control routes (`/demo/trigger`, `/demo/reset`) mounted outside the instrumented checkout app | Only the inner `/checkout` call goes through the SDK middleware |
| Per-request failure and variant override via contextvars, passed into `/checkout` through `httpx.ASGITransport` | Propagation verified by a test; the override applies to one request only |
| Diff and rewind logic only in TypeScript | One implementation; the API returns events, the dashboard derives snapshots |
| `DASHBOARD_MODE=public-demo` guard | The dashboard has no user auth, so in public mode it refuses to serve a non-demo project |
| Node 24 and Next.js 16.4.6 | Node 24 LTS per `tech.md`; Next.js pinned exactly in `package.json` |
| npm retries and a BuildKit cache mount in the dashboard Dockerfile | The registry timed out during builds |

## Known gaps (incident-explorer)

- Not-found detail pages return HTTP 200 because the loading boundary starts streaming first.
- In-process rate limiters apply per replica.
- Phase 4 is deferred: incident filters, `q` search, trace list, CP-3/CP-4, layout and performance specs, polish.

## Open decisions

Model provider and key source, Coolify host, student eligibility.

## Final results (incident-explorer)

| Check | Result |
|---|---|
| Task 11.2: full pytest, default Hypothesis profile | 405 passed, 0 failed, 0 skipped |
| Task 11.2: `mypy`, `ruff check`, `ruff format --check` | clean |
| Task 11.2: dashboard `tsc`, ESLint, Vitest, build with no `DASHBOARD_*` variables | clean, clean, 87/87, build succeeds |
| Task 11.2: Playwright against Compose | 9/9 |
| Task 12: property tests, CI profile (200 examples) | 14/15 at first; after the generator fix below, `tests/property/test_trace_events.py` 2/2 passed |
| Task 12: Compose smoke | 4 services up; ports 8001 and 5432 not published; pages return 200; DB held 21 `http_5xx` incidents, 28 complete traces, 84 events; 0 key-prefix matches in service logs |
| Task 14: full pytest re-run after the test fix, default profile | 405 passed, 0 failed, 0 skipped (240 s) |
| Task 14: `ruff check .`, `ruff format --check .` | All checks passed; 105 files already formatted |

Issue found at task 12: the Hypothesis strategy in
`tests/property/test_trace_events.py` could generate a NUL character
(U+0000). The API correctly rejects it with 422 `contains_nul`, so the
property failed on a valid rejection. The fix was in the test generator,
which now excludes NUL; the API is unchanged.

Screenshots (synthetic demo data from the running Compose stack, no key text
on any page):

| File | Page |
|---|---|
| `docs/screenshots/overview.png` | `/` at 1440×900 |
| `docs/screenshots/incidents.png` | `/incidents` at 1440 wide |
| `docs/screenshots/incident-detail.png` | newest incident, last timeline step, 1440×900 |
| `docs/screenshots/trace-success.png` | successful checkout trace, 1440×900 |
| `docs/screenshots/demo.png` | `/demo` at 1440×900 |
| `docs/screenshots/incident-mobile.png` | newest incident at 375 wide |

Deferred (Phase 4, not run): 13.1 incident filters and `q` search, 13.2
filter tests, 13.3 CP-4 filter property test, 13.4 trace list API, 13.5 CP-3
pagination property test, 13.6 URL filter state, 13.7 incidents FilterBar,
13.8 trace list page, 13.9 layout and render-time specs, 13.10 design-system
polish.

Known gap (resolved at task 14): the sidebar "Traces" link pointed to `/traces`,
which returned 404. The link was removed; it comes back with 13.8. Trace detail
pages (`/traces/[id]`) remain, linked from incidents and the demo.
