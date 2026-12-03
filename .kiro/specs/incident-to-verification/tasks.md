# Implementation Plan: incident-to-verification

## Overview

Python 3.12 for the API, the shared `checkout_v1` module and the sandbox runner (FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, httpx, pytest 8, Hypothesis 6). TypeScript strict for the dashboard (Next.js App Router, Vitest, Playwright), on Node.js 24 LTS.

The order proves the end-to-end replay first: the shared template, hash and classification code, then the sandbox runner showing buggy = `FAIL_EXPECTED` and fixed = `PASS` for the same artifact on the host without Docker. Storage, analysis and the API come next, then Compose isolation, the dashboard panel, the Playwright journey and the docs.

Each implementation sub-task writes its own targeted tests. Property tests sit in the sub-task right after the code they cover. No new service besides `replay-sandbox`, no new package and no new library. Existing specs, `regression/test_failed_checkout_keeps_balance.py`, `tests/unit/test_regression_outcome.py` and all other existing tests are not modified (Req 7.6).

## Tasks

### Phase 1 — Prove the replay

- [x] 1. Shared `checkout_v1` module
  - [x] 1.1 Implement template, fixture validation, render, hashing, job parsing and output helpers
    - `services/api/api/checkout_v1.py`, stdlib only: `INVARIANT`, `BALANCE_LINE`, `LIMITS`, `TEMPLATE` (`string.Template`, copied from the design), `validate_fixture`, `render`, `fixture_json`, `sha256`, `parse_job`, `failing_line`, `redact_output`
    - `tests/unit/test_checkout_v1.py`: golden render for `{500000, 150000, 0}` equal to the design template text; `validate_fixture` rejects missing/extra keys, `bool`, `float`, strings, out-of-range values and `amount > initial_balance`; `fixture_json` is sorted, compact UTF-8; `parse_job` accepts the design Job_Spec and rejects > 4 KiB, non-object, extra/missing keys, unknown adapter, invariant or variant, non-integer fixture and non-hex hashes; `failing_line` extracts `BALANCE_LINE` from a captured native traceback and returns `None` without `AssertionError`; `redact_output` replaces `bbk_…`, `bbr_…` and `Bearer <value>` with `<redacted>` and keeps at most the last 16 KiB, redacting before truncation
    - _Requirements: 2.5, 2.6, 3.4, 3.6, 7.1_
  - [x] 1.2 Implement outcome classification and verdict
    - `checkout_v1.py`: `_counts`, `classify`, `verdict` as in the design
    - `classify(r, variant, test_hash, fixture_hash)` also requires `r["variant"] == variant` and well-formed `code_sha256` (`buggy`/`fixed` 64-hex); `verdict` also requires reported variants `buggy` and `fixed`
    - `tests/unit/test_checkout_v1.py` (new cases): `FAIL_EXPECTED` for exit 1, `1 failed` and `BALANCE_LINE`; `PASS` for exit 0 and `1 passed` (a trailing `1 warning` is ignored); `INCONCLUSIVE` for `timeout`, `hash_mismatch`, `invalid_job`, `None`, wrong hashes, reported variant ≠ requested, missing or malformed `code_sha256`, a different assertion line, a collection error, `2 passed`, non-int `exit_code`; `verdict` example table for all nine outcome pairs plus swapped reported variants → not `VERIFIED`
    - _Requirements: 4.2, 4.3, 4.6, 7.1_
  - [x] 1.3 Write property test for template integers (CP-3)
    - `tests/property/test_investigation_props.py::prop_template_integers_only` (generator level): for arbitrary JSON values as a fixture, `validate_fixture` returns `None`, or `render` differs from `TEMPLATE.template` only on the three `$name` lines, each replaced by `str(int)` within `LIMITS`; task 5.1 extends the same test through `derive_fixture`
    - **Property 3: CP-3 Integers Only**
    - _Requirements: 2.4, 2.5_
  - [x] 1.4 Write property test for classification totality (CP-4)
    - `prop_outcome_total`: for arbitrary JSON, `None`, missing or extra fields, any `status`, `variant`, `code_sha256`, `exit_code` or `output`, and any requested variant, `classify` returns exactly one of the three Outcomes without raising, and `FAIL_EXPECTED`/`PASS` only when the Req 4.2 definition holds
    - **Property 4: CP-4 Classification Totality**
    - _Requirements: 4.2, 4.6_
  - [x] 1.5 Write property test for the VERIFIED gate (CP-5)
    - `prop_verified_requires_match`: for all outcome pairs, reported variants and reported hash pairs (matching, swapped, random, missing, non-dict results), `verdict` is `VERIFIED` iff buggy = `FAIL_EXPECTED`, fixed = `PASS`, reported variants are `buggy` and `fixed` respectively and both hash pairs equal the artifact's; `INCONCLUSIVE` iff either outcome is `INCONCLUSIVE`; else `NOT_VERIFIED`
    - **Property 5: CP-5 VERIFIED Gate**
    - _Requirements: 4.3_

- [x] 2. Sandbox runner
  - [x] 2.1 Implement `examples/checkout-demo/replay.py` with the host replay proof
    - `run_job(raw) -> dict` and `main` (`python -m replay [--once] INBOX OUTBOX`) as in the design: `parse_job` → `invalid_job`; re-render and re-hash → `hash_mismatch`; `tempfile.mkdtemp` work dir; `pytest -q -p testing -p no:cacheprovider --tb=native` subprocess with cwd = demo dir, minimal env (`PATH`, `SYSTEMROOT` if set, `CHECKOUT_VARIANT`, `PYTHONDONTWRITEBYTECODE=1`, `TMPDIR`), `timeout=30` → `timeout`; `failing_line` and `redact_output` on stdout + stderr; every result after parsing carries the `variant` it ran and `code_sha256` of the bundled `buggy/service.py` and `fixed/service.py`; `rmtree` in `finally`; atomic `.tmp` + `os.replace` result writes; inbox names restricted to `[0-9a-f]{32}\.json`, reads capped at 4097 bytes; orphaned results deleted
    - `tests/unit/test_replay_runner.py`: one artifact rendered from `{500000, 150000, 0}`; a buggy and a fixed job written to tmp inbox dirs; `python -m replay --once` as a host subprocess with cwd = demo dir; `classify` gives `FAIL_EXPECTED` on buggy and `PASS` on fixed with the artifact's hashes, on each of 5 repeats; each result reports its requested variant and `code_sha256` equal to `sha256` of the two `service.py` files; a tampered `test_hash` gives `hash_mismatch` and an unknown variant gives `invalid_job`, both with no work dir left; no SQLite file remains after a run; a result whose job file is gone is deleted on the next pass
    - _Requirements: 3.3, 3.4, 3.5, 3.6, 4.2, 7.3_
  - [x] 2.2 Write property test for generator determinism (CP-2)
    - `prop_generator_deterministic`: for any valid fixture, `render` and `fixture_json` called twice are byte-identical with equal hashes, and `replay.run_job` on a job carrying those hashes reports the same hashes and never `hash_mismatch` (`subprocess.run` monkeypatched to a stub so no pytest runs per example)
    - **Property 2: CP-2 Generator Determinism**
    - _Requirements: 2.5, 2.6, 3.3_

- [x] 3. Checkpoint - Replay proven on the host
  - Ensure all tests pass, ask the user if questions arise.

### Phase 2 — Storage, analysis and API

- [x] 4. Storage
  - [x] 4.1 Write migration `0003_verification` and mirror it in `tables.py`
    - `services/api/alembic/versions/0003_verification.py` (`down_revision = "0002_read_keys"`): `uq_incidents_project_id_id`, `analyses`, `test_artifacts`, `verifications` (linked by `test_artifact_id`) with composite PKs/FKs, `ON DELETE CASCADE`, CHECK constraints and indexes from the design; `downgrade()` drops them in reverse; `0001`/`0002` untouched
    - `api/tables.py` gains the three tables and the constraint
    - `tests/integration/test_migrations.py` (new cases): tables, checks and indexes exist after `upgrade head`; a bad `confidence`, `adapter`, `invariant_id`, `verdict` or non-hex hash is rejected; a row referencing another project's incident or artifact is rejected; deleting a trace cascades to its analyses, artifacts and verifications; downgrade to `0002` and upgrade again run cleanly
    - _Requirements: 1.1, 2.1, 4.4, 5.2, 6.1_

- [x] 5. Analysis adapter
  - [x] 5.1 Implement `api/analysis.py`
    - `_parts` (exactly one checkout snapshot, else absent), `rule_fallback` (root cause worded as "Hypothesis: …"), `derive_fixture(evs, completeness)` (complete trace, route `/checkout`, integer pre/post balance and order_count), `ModelAnalysis`, `accept_model_output`, `build_messages` (`redact` re-applied, ≤ 200 events and ≤ 24 KiB, truncation note), `call_model` (`max_tokens: 800`, streamed body capped at 32 KiB) as in the design; `call_model` uses `httpx.AsyncClient(timeout=20, transport=...)` inside `asyncio.timeout(20)`, returns `None` on any exception and logs only the exception class name
    - `tests/unit/test_analysis.py`: rule fallback "Hypothesis: non-atomic debit" citing `[snapshot, request_end]` with `high` for the demo buggy events, "insufficient evidence"/`low` with `[]` for fixed (no debit), status < 500, missing snapshot, two checkout snapshots and non-int balances; no fallback text contains "the cause is"; `derive_fixture` gives `{500000, 150000, 0}` for the demo events and `None` for every Req 2.4 case (incomplete trace, two snapshots, route other than `/checkout`, non-int `post.order_count` included); `accept_model_output` rejects extra keys, bad confidence, non-str content and unknown evidence ids; `build_messages` holds the untrusted-data system instruction, no forbidden key (also when a stored payload still holds one), no LLM or project key and no raw `<` inside `<events>`, sends at most 200 events and 24 KiB and states the truncation; `call_model` sends `max_tokens: 800` and returns `None` for a 32 KiB + 1 body (MockTransport only); `suggested_fix` is returned as text only
    - Extend `prop_template_integers_only` (task 1.3) so arbitrary `state_snapshot` payloads and Request_End statuses go through `derive_fixture`, then `render`
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.6, 1.8, 1.9, 1.10, 1.12, 2.3, 2.4, 2.5, 7.1, 7.7_
  - [x] 5.2 Write property test for evidence subset (CP-1)
    - `prop_evidence_subset`: for generated incident events and arbitrary model output (ids from the events mixed with random UUIDs), an accepted result's `evidence_event_ids` ⊆ the events' ids and output citing any other id returns `None`; `rule_fallback` cites exactly `[snapshot, request_end]` when the Req 1.5 condition holds, else `[]` with `low`
    - **Property 1: CP-1 Evidence Subset**
    - _Requirements: 1.3, 1.5, 1.6_
  - [x] 5.3 Write property test for fallback labeling (CP-7)
    - `prop_fallback_labeled`: `call_model` driven by `httpx.MockTransport` over generated behaviors (unset config, transport error, timeout, non-2xx, body over 32 KiB, invalid JSON, schema violation, unknown evidence id); the analysis is `source: llm` only when `accept_model_output` accepted it, else `rule_fallback` with `source: rules`; no real network call is possible (an unexpected request fails the test)
    - **Property 7: CP-7 Fallback Labeling**
    - _Requirements: 1.4, 1.7, 1.10, 7.7_

- [x] 6. Investigation API
  - [x] 6.1 Add config, router wiring, the analysis endpoint and the investigation GET
    - `api/config.py`: `replay_enabled`, `replay_inbox`, `replay_outbox`, `llm_base_url`, `llm_api_key` (`SecretStr`), `llm_model`; `api/main.py`: include `investigation_router`, `app.state.settings`, `app.state.replay_lock`, `app.state.llm_slot = asyncio.Semaphore(1)`, `app.state.llm_transport = None`; `replay_enabled` defaults to `False`
    - `api/schemas/investigation.py`: `AnalysisView`, `ArtifactView`, `RunView`, `VerificationView`, `Investigation`, `GenerateTestBody` (`extra="forbid"`)
    - `api/investigation.py`: `POST /incidents/{id}/analysis` (events and 24 h `llm_attempted` count read, session closed, model called only when configured, count < 50 and `llm_slot` free, a busy slot giving the rules result without waiting, `llm_attempted` set exactly when called, truncation note appended to `missing_context`) and `GET /incidents/{id}/investigation` (latest analysis and artifact; `verification` only if its `test_artifact_id` is the returned artifact's id, else `null`; `replay_enabled`); `Depends(require_reader)`, `NoParams`, `reads._not_found()`
    - `tests/integration/test_investigation_api.py`: 201 with the rules analysis for a demo buggy incident; LLM configured with `MockTransport` → `source: llm`; 50 `llm_attempted` rows in 24 h → no transport call and `source: rules`; `llm_slot` held → no transport call, `source: rules`, `llm_attempted` false; 401 for no key, unknown key and `bbk_`; the Collector still rejects `bbr_` with 401; unknown id → 404; query parameter → 422; investigation returns `null`s, then the latest rows; with a stored verification for artifact 1 and a newer artifact 2, investigation returns artifact 2 and `verification: null`; an optional real-provider smoke test (`tests/integration/test_llm_smoke.py`) is skipped unless `BLACKBOX_LLM_*` are set
    - _Requirements: 1.1, 1.4, 1.7, 1.8, 1.9, 1.11, 5.1, 5.2, 5.5, 6.1, 7.2, 7.8_
  - [x] 6.2 Implement test generation and export
    - `POST /incidents/{id}/tests` (order 401 → body 422 → `approval_required`/`unsupported_invariant` → 404 → `insufficient_evidence`), storing `render(fx)`, `fx` and both hashes, returning `invariant_text`; `GET /tests/{id}/export` with `text/x-python; charset=utf-8` and `Content-Disposition: attachment; filename="test_checkout_v1_<8 hex>.py"`
    - Integration cases: 201 with code equal to `render({500000, 150000, 0})` and hashes equal to `sha256` of the exact bytes; `approved: false`/`"true"`/missing → 422 `approval_required`; other invariant → `unsupported_invariant`; extra field → `validation_error`; fixed-variant incident and an incomplete-trace buggy incident → `insufficient_evidence`; no artifact row after any 422; export bytes and headers; foreign test id → 404
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.6, 2.7, 5.2, 7.2_
  - [x] 6.3 Implement verify with the inbox/outbox orchestrator
    - `run_variant` (atomic job write, outbox poll every 0.2 s up to `RESULT_TIMEOUT_S = 35.0`, ≤ 64 KiB result, job file deleted in `finally`); `POST /tests/{id}/verify` (order 401 → 404 → 503 `replay_disabled` → 429 `verification_quota` → 429 `replay_busy` with `Retry-After: 5`), buggy then fixed under `replay_lock`, `classify(r, variant, …)`, `verdict`, RunViews from type-checked fields (reported `variant`, `code_sha256`), one `verifications` row with `test_artifact_id`, `started_at`/`finished_at` from `app.state.clock`, scope text, `test_artifact_id`, `test_hash` and `fixture_hash` in the response
    - Integration cases, with `python -m replay` running as a background subprocess on `tmp_path` inbox/outbox dirs (stopped in teardown): 201 `VERIFIED` with buggy `FAIL_EXPECTED`, fixed `PASS`, the artifact's hashes and both runs' `code_sha256` stored, stored row matching the response; a stub result reporting the wrong variant → that run `INCONCLUSIVE`, verdict `INCONCLUSIVE`; investigation returns it; `replay_enabled` false → 503 and no row or job file; 20 rows in 24 h → `verification_quota`; lock held → `replay_busy`; neither 429 writes a job file; no sandbox with `RESULT_TIMEOUT_S` patched to 0.5 → both runs `INCONCLUSIVE`, verdict `INCONCLUSIVE`, inbox empty
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.3, 5.4, 5.5, 7.2_
  - [x] 6.4 Write property test for project isolation (CP-6)
    - `tests/integration/test_investigation_isolation.py::prop_investigation_isolation`: generated data for projects A and B; every endpoint of this spec called with B's dashboard key on A's incident or test ids returns 404 with the same body as an unknown id, A's `analyses`, `test_artifacts` and `verifications` are unchanged and no job file is written
    - **Property 6: CP-6 Project Isolation**
    - _Requirements: 5.1, 5.2_

- [x] 7. Checkpoint - API verified end to end
  - Ensure all tests pass, ask the user if questions arise.

### Phase 3 — Compose, dashboard, E2E, docs

- [x] 8. Compose sandbox
  - [x] 8.1 Add `replay-sandbox`, API volumes and env, with config and isolation tests
    - `examples/checkout-demo/Dockerfile`: `COPY services/api/api/checkout_v1.py /app/api/checkout_v1.py` (no `__init__.py`); both Dockerfiles create `/replay/inbox` and `/replay/outbox` owned by `10001:10001` before `USER`
    - `docker-compose.yml`: `replay-sandbox` and the `api` additions from the design's Sandbox Container Spec, named volumes `replay-inbox`/`replay-outbox`; the `api` service sets `BLACKBOX_REPLAY_ENABLED: "true"` explicitly with the comment that hosted deployments enable it only after these isolation checks pass there; `.env.example`: `BLACKBOX_REPLAY_ENABLED=false`, `BLACKBOX_LLM_BASE_URL=`, `BLACKBOX_LLM_API_KEY=`, `BLACKBOX_LLM_MODEL=`
    - `tests/unit/test_compose_config.py` (via `docker compose config --format json`, skipped if Docker is absent): sandbox has `network_mode: none`, user UID ≥ 1000, `read_only`, tmpfs, memory/CPU/pids limits, `cap_drop: ALL`, no `environment`/`env_file`/ports, inbox `:ro` and outbox rw; API has inbox rw and outbox `:ro`; no service mounts `docker.sock`
    - `tests/e2e/test_compose_isolation.py` (pre-release, `docker compose exec replay-sandbox`): TCP connect to `api:8000` and `1.1.1.1:53` fails; no `BLACKBOX_`/`SDK_`/`POSTGRES_` variable; `id -u` ≥ 1000; `/var/run/docker.sock` absent; writing to `/app` fails; image contents: `python -c "import pytest"` succeeds, `testing.py`, `buggy/service.py`, `fixed/service.py` and `api/checkout_v1.py` exist, and a `python -m replay --once` self-check job on `/tmp` inbox/outbox dirs yields `status: ran` with both `code_sha256` values
    - _Requirements: 3.1, 3.2, 5.5, 7.5_

- [x] 9. Dashboard
  - [x] 9.1 Add the API client calls and BFF action routes
    - `lib/api.ts`: optional `timeoutMs` on `call()` (default 5000); `investigation`, `analyze` (25 000 ms), `generateTest`, `verify` (95 000 ms); `lib/types.ts`: `Analysis`, `TestArtifact`, `Run`, `Verification`, `Investigation`; `lib/bff.ts`: `analyzeIncident`, `generateTest`, `verifyTest`
    - `app/api/incidents/[id]/analysis/route.ts`, `app/api/incidents/[id]/tests/route.ts`, `app/api/tests/[id]/verify/route.ts`: `postPreamble(req, demoLimiter)`, `allowlist` (`{}`; `{invariant_id: string ≤ 128, approved: boolean}`), `UUID_RE` on `id`, then 201 or `resultError(r)`
    - `route.test.ts` per route with mocked `lib/api.ts`: guard 503, 415, 429 before any upstream call, 413, extra field → 422 with no value echoed, non-UUID id → 422 with no upstream call, upstream 422 codes forwarded with only `code`/`message`/`details`, timeouts passed as 25 000 / 95 000 ms, success body forwarded with 201 and no key string; the existing public-demo guard covers the new routes, so a public dashboard serves only the synthetic demo project
    - _Requirements: 5.6, 5.8_
  - [x] 9.2 Build the Investigation_Panel and wire it into the incident page
    - `components/StatusBadge.tsx`: `verdict` and `outcome` kinds (tone, icon, text label); `components/InvestigationPanel.tsx` with the Analysis, Test and Verify sections, loading/error/disabled states and `?step=` evidence links from the design; `app/incidents/[id]/page.tsx` fetches `api.investigation(id)` and passes `stepByEventId`
    - Run cards show the reported variant and `code_sha256` buggy/fixed; the verdict shows "Applies to artifact {test_artifact_id}" with its `test_hash` and `fixture_hash`
    - `components/InvestigationPanel.test.tsx`: "Generate test" disabled until the approve checkbox is checked and no request sent before; root cause under "Hypothesis (evidence-based, not a confirmed diagnosis)"; source labels "AI"/"Rule-based fallback"; "Advisory, not applied"; artifact id, test/fixture hashes and both code fingerprints shown with the verdict; evidence id linked to `?step=N`, plain text when unknown; verify disabled with "Replay is disabled on this host" and "Recorded run · {finished_at}" when `replay_enabled` is false; a `<script>` string in root cause or output renders as text; verdict and outcome badges carry text labels; `aria-busy` while loading; error code and message shown on failure
    - _Requirements: 1.12, 6.2, 6.3, 6.4, 6.5, 6.6, 6.7, 6.8_
  - [x] 9.3 Update the docs
    - `README.md`: the investigation workflow, the LLM env variables (optional; rules fallback without them), `BLACKBOX_REPLAY_ENABLED` (local Compose only), that a `fixed`-variant incident shows no debit and is rejected with `insufficient_evidence`, that the inferred `amount = pre.balance - post.balance` is valid only for the supported `checkout_v1` scenario (observed partial debit of a failed checkout) and is not a general method, that the public dashboard stays synthetic-demo only, and the `bbr_` key as the "dashboard key"
    - `.kiro/steering/security.md`: describe the `bbr_` Read_Key as the "dashboard key" that permits reads and the bounded actions of this spec and cannot ingest
    - `docs/kiro-usage.md`: one entry for this spec (prompt, decisions, artifacts, outcome)
    - _Requirements: 2.8, 2.9, 5.7, 5.8_

- [x] 10. End-to-end journey
  - [x] 10.1 Write the Playwright investigation journey
    - `apps/dashboard/e2e/investigation.spec.ts` against Compose (no LLM key set): trigger the buggy failure on `/demo`, open the incident, "Analyze incident" → "Rule-based fallback" with a non-atomic debit root cause, approve the invariant, "Generate test" → code and both hashes shown, "Reproduce & verify" → buggy card "Failed as expected", fixed card "Passed", `VERIFIED` badge with the scope text; no `bbk_`/`bbr_` string in any browser response
    - _Requirements: 7.4, 6.6_

- [x] 11. Final checkpoint - Full suites
  - Ensure all tests pass, ask the user if questions arise.
  - Run `ruff check`, `ruff format --check`, `mypy --strict`, the full Python suite (unit, property, integration, security), `npx vitest run`, Playwright and `tests/e2e/test_compose_isolation.py` against Compose; confirm `git diff` shows no change to existing test files.
  - _Requirements: 7.6_

## Notes

- All tasks are required; there are no optional tasks. Implementation sub-tasks: 1.1–1.5, 2.1–2.2, 4.1, 5.1–5.3, 6.1–6.4, 8.1, 9.1–9.3, 10.1 (20 total).
- Property tests use the workspace Hypothesis profiles (`ci` 200, `dev` 50) and carry `# Feature: incident-to-verification, Property N: <title>`. CP-1 to CP-5 and CP-7 live in `tests/property/test_investigation_props.py`, so the tasks writing that file run in separate waves.
- `from api.checkout_v1 import ...` works on the host through the editable API package and in the sandbox image through the implicit namespace package `/app/api/`. A stale image copy re-renders different hashes and yields `hash_mismatch`, never a false VERIFIED.
- No real LLM key is available, so the LLM adapter is tested only through `httpx.MockTransport` (`app.state.llm_transport`, `call_model`). The real-provider smoke test in 6.1 is optional and runs only if a key is supplied.
- Run Hypothesis with the `dev` profile locally. During tasks run only the targeted tests; the full suite runs only at the final checkpoint (task 11).
- The host replay test (2.1) is the key proof and needs no Docker. Docker-based checks (8.1 isolation, 10.1 Playwright) run pre-release against Compose.
- PyYAML is not installed, so 8.1 reads Compose through `docker compose config --format json`.
- Hosted deployments leave `BLACKBOX_REPLAY_ENABLED` unset until sandbox isolation is confirmed on that host; the panel then shows stored runs labeled "Recorded run".

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3"] },
    { "id": 2, "tasks": ["1.4", "2.1"] },
    { "id": 3, "tasks": ["1.5"] },
    { "id": 4, "tasks": ["2.2"] },
    { "id": 5, "tasks": ["3"] },
    { "id": 6, "tasks": ["4.1"] },
    { "id": 7, "tasks": ["5.1"] },
    { "id": 8, "tasks": ["5.2", "6.1"] },
    { "id": 9, "tasks": ["5.3", "6.2"] },
    { "id": 10, "tasks": ["6.3"] },
    { "id": 11, "tasks": ["6.4"] },
    { "id": 12, "tasks": ["7"] },
    { "id": 13, "tasks": ["8.1", "9.1"] },
    { "id": 14, "tasks": ["9.2", "9.3"] },
    { "id": 15, "tasks": ["10.1"] },
    { "id": 16, "tasks": ["11"] }
  ]
}
```
