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

### incident-to-verification

Prompt: one workflow on the incident page, analysis → approved invariant →
generated regression test → reproduction on `buggy` → verification on `fixed`,
with a strict VERIFIED verdict (PRD FR-06 to FR-10). Spec files:
`.kiro/specs/incident-to-verification/{requirements,design,tasks}.md`; tasks
executed through orchestrated sub-agents.

Decisions:

| Decision | Reason |
|---|---|
| The API is the replay orchestrator; no separate orchestrator service | One less service; verify runs inside one API request (two sandbox runs, under 90 s) |
| Template, render, hashes, job parsing, classification and verdict in one stdlib-only file, `services/api/api/checkout_v1.py`, copied into the sandbox image | One copy of the code; a stale copy re-renders different hashes and gives `hash_mismatch`, never a false VERIFIED |
| `replay-sandbox` reuses the checkout-demo image with another command | No new image or library; the sandbox has only the bundled `buggy` and `fixed` code |
| LLM client is plain `httpx` against an OpenAI-compatible endpoint, optional | No LLM SDK (blocklist); rule-based fallback when unset, invalid, over quota or busy |
| Fixture `amount = pre.balance - post.balance`, `checkout_v1` only | Valid only for the observed partial debit of a failed checkout; `fixed` incidents show no debit and get 422 `insufficient_evidence` |
| `BLACKBOX_REPLAY_ENABLED` defaults to `false` in code, `.env.example` and Compose; a local `.env` sets `true`. Production Compose publishes no host port; `docker-compose.local.yml` adds loopback-only ports for local use | Hosted replay only after the isolation checks pass on that host |
| The `bbr_` read key is the "dashboard key" for reads and these bounded actions | No new key type; it still cannot ingest |

Artifacts: `services/api/api/{checkout_v1,analysis,investigation}.py`,
`services/api/api/schemas/investigation.py`, migration `0003_verification.py`,
`examples/checkout-demo/replay.py`, the `replay-sandbox` service in
`docker-compose.yml`, `.env.example` entries, the dashboard investigation
panel and BFF routes, tests under `tests/` and `apps/dashboard`, and the
README and `security.md` updates.

Testing limits: no real LLM API key was available. Only the rule-based
fallback and the LLM adapter against `httpx.MockTransport` were tested. The
real-provider smoke test `tests/integration/test_llm_smoke.py` is skipped
without `BLACKBOX_LLM_*`.

Results:

| Check | Result |
|---|---|
| Host replay proof (`tests/unit/test_replay_runner.py`), same artifact | buggy `FAIL_EXPECTED`, fixed `PASS`, `VERIFIED` on 5/5 repeats |
| Checkpoint 7: unit + property | 140 passed |
| Checkpoint 7: integration | 234 passed, 1 skipped (LLM smoke) |
| Compose config and sandbox isolation (`tests/e2e/test_compose_isolation.py`) | 9 passed: no network, no platform env, UID 10001, read-only root, no `docker.sock`, 256 MiB / 0.5 CPU / 64 pids, `cap_drop: ALL` |
| Dashboard Vitest after the BFF routes | 125/125 |
| Playwright journey, trigger → analyze → generate → verify → VERIFIED (task 10.1) | passed; full Playwright suite 10/10 against Compose (after a dashboard restart to reset the in-process demo limiter, which returned 429 on the first run) |
| Final: `ruff check`, `ruff format --check`, `mypy --strict` | clean (121 files formatted, 34 source files typed) |
| Final: full pytest (unit 295, property 22, integration 235, security 32, e2e 6) | 589 passed, 1 skipped (LLM smoke, `BLACKBOX_LLM_*` unset) |
| Final: dashboard `tsc --noEmit`, `eslint .`, Vitest | clean, clean, 134/134 |
| Final: existing test files | unchanged except the planned append to `tests/integration/test_migrations.py` (156 lines added, 0 removed) |

Known limitations:

- The rate limiters, the replay lock and the LLM in-flight slot are
  in-process, so they apply per API replica.
- `checkout-demo` and `replay-sandbox` share one image and must be rebuilt
  together. A stale sandbox image gives `hash_mismatch` (INCONCLUSIVE), never
  a false VERIFIED.
- The API and the sandbox both run as UID 10001.
- Verify can hold a BFF request for up to 95 s.
- One intermittent integration-test setup error was seen once and could not
  be reproduced.

### ui-redesign

Prompt: final UI/UX pass on the dashboard with a Flight Recorder identity
(graphite dark theme, recorder orange), no backend change, no new dependency,
no mock data, existing e2e selectors kept. Spec files:
`.kiro/specs/ui-redesign/{requirements,design,tasks}.md`; tasks executed
through orchestrated sub-agents, design choices filtered from the
`ui-ux-pro-max` skill through `ponytail.md`.

Decisions: one new token (`--color-brand-hover`) with its contrast pairs;
lucide icons and an in-house Python tokenizer instead of new libraries;
trigger bars as native `<meter>` (no `style=` props); no activity chart
because `GET /overview` has no time buckets; the screenshot spec holds the
first trace poll so the playground result is visible before it navigates to
the incident (the response itself is real, only delayed).

Artifacts: `components/{ui,Logo,NavLinks,CodeBlock,TriggerBars}.tsx`,
`lib/highlight.ts`, restyled pages and components, new Vitest files,
`e2e/screenshots.spec.ts`, the screenshots above (`demo.png` removed,
replaced by `playground.png`).

Results (task 9, re-run after the polish pass: large verdict headline,
"Failing assertion" strip, exported `VERDICT` map, full-width playground radio
cards, content-sized order summary, `animations: "disabled"` captures):

| Check | Result |
|---|---|
| Dashboard Vitest, `tsc --noEmit`, `eslint .`, `npm run build` | 167/167 (21 files), clean, clean, build succeeds |
| Contrast pairs | 5 added for the verdict headline: `fg` on `ok-tint` 13.44 and `warn-tint` 12.94; `fg-muted` on `ok-tint` 6.82, `warn-tint` 6.57, `incident-tint` 7.25 |
| `docker compose build dashboard`, `docker compose up -d` | built and started; no 429 from the demo limiter, no restart needed |
| Playwright against Compose | 10 passed, 1 skipped (screenshots spec without `SCREENSHOTS=1`) |
| Screenshot spec with `SCREENSHOTS=1` | 1 passed, 8 files written (adds `playground-mobile.png`), both 375 px scroll checks passed |

Visual review of the re-capture: green "Verified" headline only in the
VERIFIED banner; buggy run strip shows `AssertionError: assert 350000 ==
500000`; stepper shows "Step 4 of 4" with no current step once verified;
playground radio cards are equal width. No defects found, no code changed.

Visual review issue found and fixed: the overview trigger bars rendered in
Chromium's default meter colors (green fill, light grey track), because the
UA meter gradient image painted over the token background colors. `bg-none`
on the meter pseudo-elements fixed it (`components/TriggerBars.tsx`); bars
now use `incident` on `raised`.

Known limitations: the State pane title "State at step N" uses the 0-based
timeline index while the rewind controls show 1-based "Step N of M" (not
changed; it predates this spec). `trace-success.png` was not re-captured.
The incidents list still contains the seeded `<img src=x onerror=alert(1)>`
route from the escaping e2e test, rendered as text.

### business-invariant-engine

Prompt: let developers declare business invariants as data in the SDK, open
incidents from confirmed violations even on HTTP 200, add a silent
double-charge demo, and make it replayable with a second checkout template
and a strict verdict. Spec files:
`.kiro/specs/business-invariant-engine/{requirements,design,tasks}.md`; tasks
executed through orchestrated sub-agents.

Spec revisions requested by the user during review (8):

| # | Revision |
|---|---|
| 1 | VerificationPanel computes the expected balance per invariant (`initial_balance`, or `initial_balance - amount` for `checkout_debits_once`) |
| 2 | Generic rule-based fallback for any operation, pairing a violation with its snapshot through `parent_event_id` |
| 3 | Backend matches the requested invariant to the incident's, and fixture derivation requires complete, consistent evidence |
| 4 | Structured Result_Event validation at ingestion, with Legacy_Violation (no `result` key) compatibility kept |
| 5 | Missing evidence or heuristics never produce a corruption callout or a violation |
| 6 | SDK bounds: at most 32 rules and 8 `when` clauses, integers up to 2^53−1, `add`/`sub` overflow gives insufficient evidence |
| 7 | Double-charge result card states the overcharge ("charged Rp 300,000 — Rp 150,000 more than the price") |
| 8 | Strict VERIFIED, including identical `code_sha256` fingerprints on both runs |

Also decided: `GET /overview/activity` excludes records stamped after now.

Artifacts: `packages/blackbox-sdk/blackbox/invariants.py`, `config.py` and
`hooks.py` changes (`init(invariants=...)`, `capture_state(..., inputs=...)`);
`services/api/api/{incidents,checkout_v1,analysis,investigation,reads}.py`,
migration `0004_invariant_artifacts.py`; checkout-demo `failure.py`, `db.py`,
both services, `app.py` (`SAFE_FIELDS["checkout.input"]`, `DEBIT_RULE`),
`demo.py` (`double_charge`), `regression/test_checkout_debits_once.py`;
dashboard investigation panel and demo panel changes; tests under `tests/`
and `apps/dashboard`; README section "Business invariants".

Results so far:

| Check | Result |
|---|---|
| SDK tests | 140 passed |
| Checkpoint 4: unit + property | 465 passed |
| Checkpoint 4: integration | 266 passed, 1 skipped (LLM smoke) |
| Host replay, both invariants | 5/5 VERIFIED each; buggy debit run fails at `AssertionError: assert 200000 == (500000 - 150000)` |
| Task 5.3 targeted tests | 144 passed; an HTTP 200 incident row has trigger `invariant_violation`, invariant `checkout_debits_once` |
| Sandbox isolation (`tests/e2e/test_compose_isolation.py`) | 10 passed, including the debit self-check |
| Dashboard Vitest, `npm run build` | 227/227, build succeeds |
| Playwright against Compose (task 8.1) | 11 passed, 1 skipped (screenshots) |
| Final Python suite (task 10: unit, property, integration, security, e2e) | 845 passed, 1 skipped (LLM smoke) |
| Final dashboard (task 10) | Vitest 227/227 in 24 files; `tsc --noEmit`, `eslint .` clean; `npm run build` succeeds |
| Final lint (task 10) | `ruff check`, `ruff format --check`, `mypy` (35 files) clean |

Known limitations:

- `failed_checkout_keeps_balance` is template-only, not a live rule.
- The server trusts the rule results the SDK reports and does not
  re-evaluate them.
- Fixture adapters and templates exist only for checkout; other invariants
  are investigable but not replayable.
- `opentelemetry-api` appeared as a transitive pip dependency in one image
  build; which package pulls it in was not verified.
- Rate limiters are in-process, so they apply per API replica.
- `docs/screenshots/double-charge-verification.png` was not captured: the
  Compose DB reached the 20 verifications per project per 24 h quota.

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

Screenshots: superseded by the visual-redesign table at the end of this file.

Deferred (Phase 4, not run): 13.1 incident filters and `q` search, 13.2
filter tests, 13.3 CP-4 filter property test, 13.4 trace list API, 13.5 CP-3
pagination property test, 13.6 URL filter state, 13.7 incidents FilterBar,
13.8 trace list page, 13.9 layout and render-time specs, 13.10 design-system
polish.

Known gap (resolved at task 14): the sidebar "Traces" link pointed to `/traces`,
which returned 404. The link was removed; it comes back with 13.8. Trace detail
pages (`/traces/[id]`) remain, linked from incidents and the demo.

## visual-redesign (task 10: final verification, screenshots, docs)

Prompt: "Execute task 10 of `.kiro/specs/visual-redesign`": run the dashboard
and backend gates, rebuild Compose, run all Playwright specs, extend
`e2e/screenshots.spec.ts` to desktop + mobile captures, view every PNG, fix
visual defects (at most 3 rounds), and record the results here.

Decisions:
- The screenshot spec emulates `prefers-reduced-motion: reduce`, so Recharts
  skips its JS draw-in, and uses `animations: "disabled"` for CSS. The overview
  waits for a `.recharts-surface` and for zero `.skeleton` placeholders.
- Each state is captured at 1440×900 and then at 375×812 in the same page
  session, so the investigation and verification mobile shots show the same
  generated test and verdict. Every mobile shot asserts
  `scrollWidth <= clientWidth`.
- Captures scroll to the top first. Sticky bars are drawn at the current
  scroll offset in a full-page capture, which had put the mobile top bar in
  the middle of the page.
- `trace-success.png` and `incident-mobile.png` were deleted. The only
  reference to them was the old table in this file, which this entry replaces.
  README references no screenshots.

Results:

| Check | Result |
|---|---|
| `npx vitest run` | 22 files, 207/207 passed (also after the fixes) |
| `npx tsc --noEmit`, `npx eslint .` | clean, clean (also after the fixes) |
| `npm run build` | succeeds (also after the fixes) |
| `tests/integration/test_activity.py` (test DB on 55432, `HYPOTHESIS_PROFILE=dev`) | 17 passed |
| `tests/integration tests/security tests/unit tests/property` | 607 passed, 1 skipped (`test_llm_smoke.py`, LLM env unset), 381 s |
| `ruff check .`, `ruff format --check .`, `mypy` | clean; 122 files formatted; no issues in 34 files |
| `docker compose build dashboard api` | built (`npm ci` from `package-lock.json`, which pins recharts 3.11.3 and react-is 19.3.1) |
| `npx playwright test` | 10 passed, 1 skipped (screenshots), before and after the fixes; no spec or assertion changed |
| `SCREENSHOTS=1 npx playwright test e2e/screenshots.spec.ts` | 1 passed, 15 PNGs written |

Visual defects found in round 1 and fixed in round 2:

| Defect | Fix |
|---|---|
| The sidebar background and border ended at 900 px on every page taller than the viewport, because the sticky `h-screen` header carried the surface | `AppShell.tsx`: an outer column carries the surface and border and stretches with the page; the sticky header stays inside it |
| The mobile top bar was drawn mid-page in long captures | The spec scrolls to the top before each capture (a capture artifact, not a product bug) |
| State corruption figures wrapped inside their boxes ("500,00 / 0", "-150,0 / 00") in the ~300 px desktop pane | `StateCorruption.tsx`: Before and After share a row; Difference spans the full width |
| Mobile incident header split the opened time mid-token ("13:5 / 0:06") | `IncidentHeader.tsx`: metadata uses `break-words` instead of `break-all` |
| Last x-axis tick ("13:00", "12-03 12:00") clipped at the right edge of the area and line charts | `Charts.tsx`: right margin raised from 8 to 24 |
| Status bars wasted about 124 px on a label gutter sized for "No recorded status" when that class was absent | `Charts.tsx`: the gutter is 40 px unless the `none` class is present |
| The playground headphone art was pinned to the top of a tall well, leaving empty space below | `ProductIllustration.tsx`: the art is centered vertically |

Screenshots (synthetic demo data from the Compose stack, one real
failure/buggy checkout, nothing mocked):

| File | Page |
|---|---|
| `docs/screenshots/overview.png` / `overview-mobile.png` | `/` (24 h), charts drawn |
| `docs/screenshots/overview-7d.png` | `/?range=7d`, desktop |
| `docs/screenshots/incidents.png` / `incidents-mobile.png` | `/incidents` |
| `docs/screenshots/incident-detail.png` / `incident-detail-mobile.png` | the new incident at its last step, with the State corruption callout |
| `docs/screenshots/investigation.png` / `investigation-mobile.png` | after analyze + approve + generate |
| `docs/screenshots/verification.png` / `verification-mobile.png` | after verify, with the Verified hero |
| `docs/screenshots/playground.png` / `playground-mobile.png` | `/demo` before checkout |
| `docs/screenshots/playground-result.png` / `playground-result-mobile.png` | after the failed checkout, with the first `/api/traces/**` poll held |

Desktop shots are 1440 wide and mobile shots 375 wide, all full page.

Limitations:
- On a shared Compose DB the charts show whatever earlier runs recorded. The
  latency chart shows isolated dots for buckets with requests and leaves gaps
  between them, which is the specified behavior.
- Full-page desktop captures show the sticky sidebar content (logo, nav, the
  "Break a checkout" card) only within the first 900 px.
- On desktop, "Incidents by trigger" leaves empty space below its three bars
  because its row is as tall as the Verification donut beside it. I left it
  as is.
- The incidents list still includes rows seeded by the escaping e2e spec.
- I reviewed the screenshots visually. I did not run a separate automated
  contrast or a11y scan beyond the existing a11y spec and `lib/contrast.test.ts`.

### Production credential isolation (Coolify Raw Compose)

- **Prompt:** Coolify v4.7.10 injected project-wide credentials into `replay-sandbox`; fix it at deployment level, fail closed, keep replay disabled.
- **Decision:** a dedicated `docker-compose.coolify.yml` for Raw Compose deployment with per-service `environment:`, no `env_file`, explicit Traefik labels for `dashboard:3000`, external named volumes; `--require-isolation` in the sandbox runner (allowlisted env names, credential-shaped values, mounts, interfaces via `socket.if_nameindex()`, non-root, read-only `/app`, secret files); root `.dockerignore` for `.env`.
- **Results:** full Python suite 885 passed, 1 skipped (LLM smoke); `test_compose_isolation.py` 11 passed locally; a sandbox started with an injected fake key answered `isolation_failed` and ran nothing; the same job without it ran. Not yet run on Coolify: see `docs/deploy-coolify.md`, step 3.
