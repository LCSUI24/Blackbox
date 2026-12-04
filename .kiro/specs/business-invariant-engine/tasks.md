# Implementation Plan: business-invariant-engine

## Overview

The SDK, the API, the shared `checkout_v1` module and the sandbox runner use Python 3.12 (FastAPI, Pydantic v2, SQLAlchemy 2 async, Alembic, pytest 8, Hypothesis 6). The dashboard uses TypeScript strict (Next.js App Router, Vitest, Playwright) on Node.js 24 LTS.

The order follows the critical path. First comes the SDK rule interpreter, which every later step depends on. Next is the demo double-charge mechanism, proven on the host by a hand-written regression test (buggy fails at the debit assertion, fixed passes, 5 repeats). After that come the second `checkout_v1` template and the replay runner, proven through `python -m replay` with matching Code_Fingerprints. The API, Compose image check, dashboard, Playwright and docs follow.

Each implementation sub-task writes its own targeted tests. Property tests are folded into the sub-task that implements the covered code. No new service, package or library. The existing `regression/test_failed_checkout_keeps_balance.py`, `tests/unit/test_regression_outcome.py` and `tests/unit/test_replay_runner.py` are not modified. Existing tests change only where listed in the Notes.

## Tasks

### Phase 1 — SDK invariant engine

- [x] 1. SDK rules and evaluation
  - [x] 1.1 Implement `blackbox/invariants.py` and the `init(invariants=...)` validation
    - `packages/blackbox-sdk/blackbox/invariants.py`, stdlib only: `OPS`, `ID`, `REF`, `MAX_DEPTH = 4`, `MAX_RULES = 32`, `MAX_WHEN = 8`, `MAX_INT = 2**53 - 1`, `RuleError`, `validate_rules(rules, safe_fields)`, `evaluate(rule, snapshot)` as in the design (collect every missing ref, `when` false → `None`, `missing` sorted and de-duplicated, `type(x) is int` so `bool` fails, fields beyond `MAX_INT` count as missing, `add`/`sub` overflow → value `None` → `INSUFFICIENT_EVIDENCE`, non-dict snapshot roots treated as empty)
    - `blackbox/config.py`: `Config.invariants: dict[str, tuple[Rule, ...]]`; `init(..., invariants=None)` calls `validate_rules` and re-raises `RuleError` as `ConfigurationError(str(e)) from None`; `__init__.py` exports nothing new
    - `tests/unit/test_sdk_invariants.py` (new): inventory rule `post.stock >= 0` gives `PASS`, `VIOLATED` and `INSUFFICIENT_EVIDENCE` through `evaluate`; one `ConfigurationError` per 1.2 case (unknown key, unknown `op`, `bool`/float/string literal, literal `2**53`, malformed ref, ref to a non-`int` or undeclared field, depth 5, duplicate `id`, undeclared `operation`, 33 rules, 9 `when`), each message naming the id or index and field path and containing no planted value; AST scan of `invariants.py` finds no `eval`, `exec`, `compile`, `getattr`, `__import__` or `importlib`; a field of `2**53` and an `add` of two `MAX_INT` values each give `INSUFFICIENT_EVIDENCE`, never `VIOLATED`; exactly 32 rules and 8 `when` are accepted
    - `tests/property/test_sdk_invariants.py` (new): `prop_missing_never_violated` (generators include out-of-range fields and overflowing `add`/`sub`), `prop_eval_model` (reference model: direct Python comparison over the same integers, evaluated twice), `prop_rule_validation` (arbitrary JSON-like entries: accepted and in grammar, or `ConfigurationError` without planted strings/numbers; accepted rules never raise on arbitrary JSON-like snapshots)
    - **Property 1: CP-1 Missing evidence is never a violation** (`# Feature: business-invariant-engine, Property 1: Missing evidence is never a violation`)
    - **Property 2: CP-2 Evaluation matches a reference model**
    - **Property 3: CP-3 Rule grammar is closed**
    - _Requirements: 1.1, 1.2, 1.3, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 9.1_
  - [x] 1.2 Wire `inputs=` and Result_Events into `capture_state`
    - `blackbox/hooks.py`: `capture_state(..., inputs=None)`; inputs filtered by `safe_fields["<operation>.input"]` with `input.<f>` in `missing_fields`; `"input"` in the payload only when `inputs` is passed; snapshot dropped → no Result_Events; each rule evaluated on `redact(payload)` inside `try`/`except Exception: count_drop()`; `VIOLATED` → `domain_event` `invariant_violation`, else `invariant_check`, parent = snapshot id, payload bypassing the user schema but redacted and size-checked
    - `tests/unit/test_sdk_invariants.py` (new cases): inventory rule end to end through `capture_state` (three results, operations and parent ids); `inputs` filtered and a forbidden key under `inputs` redacted; no `.input` schema → `input == {}`; a patched raising `evaluate` → drop counted, no `VIOLATED`, the request's response unchanged; a dropped snapshot (full queue) → no Result_Event; oversized or malformed `pre`/`post`/`inputs` (huge ints, deep nesting, non-dict values) leave the app call's return value and exceptions unchanged and only count drops or record `INSUFFICIENT_EVIDENCE`; a forbidden key planted in `pre`/`post`/`inputs` is absent from both the snapshot and the Result_Event
    - `tests/property/test_sdk_invariants.py`: `prop_no_rules_unchanged`
    - **Property 8: No rules, no change**
    - _Requirements: 1.4, 1.5, 2.1, 2.5, 2.7_

### Phase 2 — Demo double charge

- [x] 2. Checkout-demo double-charge mechanism
  - [x] 2.1 Implement the lost-commit-ack injection, both services, the demo scenario, and characterization and regression tests
    - `examples/checkout-demo/failure.py`: `FailureToggle(override)`, `ack_override`, `CommitAckLost`, `lose_commit_ack`; `db.py`: `commit(conn, attempt)`, `insert_order(..., order_id=None)`, `order_exists`; `buggy/service.py` retries the debit without idempotency; `fixed/service.py` uses one `order_id` per call and returns early if it exists; `app.py`: `SAFE_FIELDS["checkout.input"]`, `DEBIT_RULE`, `init(..., invariants=[DEBIT_RULE])`, `capture_state(..., inputs={"amount": body.amount})`; `demo.py`: scenario `double_charge` setting and resetting `ack_override`; `testing.py`: `lose_commit_ack` fixture disabled on teardown
    - Characterization (`tests/unit/test_checkout_service.py`, `test_checkout_db.py`, `test_demo.py`, extended): double charge buggy → 200, balance 200000, 1 order; fixed → 200, 350000, 1 order; success and failure keep today's status, balance and orders on both variants; `commit` raises `CommitAckLost` only on attempt 0 with the toggle on and the write is durable; `double_charge` accepted by `/demo/trigger`; each repeated 5 times
    - Instrumented (`tests/unit/test_checkout_instrumented.py`, extended): double charge buggy emits `request_start`, `state_snapshot` (with `input.amount`), `domain_event invariant_violation` (`expected` 350000, `actual` 200000, parent = snapshot), `request_end` 200; fixed emits `invariant_check` `PASS`; failure path records no Result_Event
    - Regression (host proof): `examples/checkout-demo/regression/test_checkout_debits_once.py` with the Debit_Template body and fixed constants `{500000, 150000, 0}`; `tests/unit/test_regression_debit_outcome.py` runs it as a pytest subprocess per variant, 5 repeats: buggy fails with `AssertionError` at `assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE - AMOUNT`, fixed passes
    - _Requirements: 4.1, 4.2, 4.3, 4.5, 6.4_

### Phase 3 — Template and replay

- [x] 3. Second template and replay proof
  - [x] 3.1 Add `DEBIT_TEMPLATE`, invariant-keyed classification and the fingerprint verdict rule
    - Before editing, record `sha256(render({500000, 150000, 0}))` of the current failed-checkout template as a golden constant in `tests/unit/test_checkout_v1.py`
    - `services/api/api/checkout_v1.py`: `DEBIT_INVARIANT`, `DEBIT_TEMPLATE`, `DEBIT_LINE`, `TEMPLATES`, `EXPECTED_LINES`; `render(f, invariant=INVARIANT)`; `parse_job` accepts any `TEMPLATES` key; `classify(..., invariant=INVARIANT)` uses `EXPECTED_LINES[invariant]`; `verdict` also requires `rb["code_sha256"] == rf["code_sha256"]`; `TEMPLATE` unchanged
    - VERIFIED stays strict and is tested as one rule: both runs report the Artifact's `test_hash` and `fixture_hash`, requested variant = reported variant for each run, buggy `FAIL_EXPECTED` only on `EXPECTED_LINES[invariant]`, fixed `PASS`, identical `code_sha256`; dropping any one condition gives `NOT_VERIFIED` or `INCONCLUSIVE`
    - `tests/unit/test_checkout_v1.py` (extended): golden hash and golden text unchanged; debit render golden; `parse_job` accepts both invariants and rejects others; `tests/unit/test_checkout_v1_verdict.py` (extended): debit `FAIL_EXPECTED` only on `DEBIT_LINE`, `BALANCE_LINE` under the debit invariant → `INCONCLUSIVE`, differing fingerprints → not `VERIFIED`, swapped reported variants → not `VERIFIED`, one mismatched hash per run → not `VERIFIED`
    - `tests/property/test_investigation_props.py`: update `test_prop_verified_requires_match` so generated VERIFIED pairs share `code_sha256` and add fingerprint-mismatch and invariant draws to the generators
    - **Property 6: CP-6 VERIFIED gate with fingerprints**
    - _Requirements: 5.4, 6.1, 6.2, 6.3_
  - [x] 3.2 Render the job's invariant in the sandbox runner and prove both invariants on the host
    - `examples/checkout-demo/replay.py`: `c.render(fixture, job["invariant"])`; no other change to limits or isolation
    - `tests/unit/test_replay_invariants.py` (new): for each Supported_Invariant, one artifact from `{500000, 150000, 0}`, buggy and fixed jobs through `python -m replay --once` as a host subprocess, 5 repeats: buggy `FAIL_EXPECTED` (debit: on `DEBIT_LINE`), fixed `PASS`, both results report identical `code_sha256` equal to the hashes of the two `service.py` files, and `verdict` is `VERIFIED`; an unknown invariant gives `invalid_job` and a tampered hash gives `hash_mismatch`; record the buggy debit run's real `AssertionError` line (expected form `assert 200000 == (500000 - 150000)`) and copy it verbatim into the 7.1 dashboard fixture; if pytest renders it differently, 7.1 parses the recorded form instead
    - _Requirements: 6.1, 6.4, 6.5, 9.3_

- [x] 4. Checkpoint - Engine, demo and replay proven on the host
  - Ensure all tests pass, ask the user if questions arise.

### Phase 4 — API

- [x] 5. API support
  - [x] 5.1 Write migration `0004_invariant_artifacts` and the activity upper bound
    - `services/api/alembic/versions/0004_invariant_artifacts.py` (`down_revision = "0003_verification"`): replace `test_artifacts_invariant_id_check` with the two-value `IN`; `downgrade()` restores the old CHECK; `api/tables.py` mirrors it; existing migrations untouched
    - `api/reads.py`: `window(col)` becomes `and_(col >= start, col <= now)`; buckets, range and shape unchanged
    - `tests/integration/test_migrations.py` (extended): `checkout_debits_once` accepted, another id rejected, downgrade to `0003` and upgrade again run cleanly; `tests/integration/test_activity.py` (extended): a record stamped at now is counted and one at now + 1 µs is excluded, for traces, incidents, latency events and verifications; `tests/property/test_overview.py`: `prop_activity_no_future`
    - **Property 7: CP-7 Activity excludes the future**
    - _Requirements: 8.1, 8.2, 9.4_
  - [x] 5.2 Extend `analysis.py`: generic invariant fallback and checkout debit fixture
    - `_parts` unchanged; new `_violations(evs, invariant_id=None)` pairs each Confirmed_Violation (`confirmed_violation` from `api/incidents.py`, added here; 5.3 wires it into `trigger_of`) with the `state_snapshot` named by its `parent_event_id`, any operation
    - `rule_fallback` generic branch first, for any operation: from the first pair with a resolved snapshot, "Hypothesis: business invariant … Expected …, actual … (difference …) while the request returned HTTP …", cites `[result, snapshot]`, `medium`; an unresolved parent falls through to the existing branches
    - `derive_fixture(evs, completeness, invariant=INVARIANT)` debit branch stays checkout-only and separate from the fallback, as in the design: exactly one Confirmed_Violation of `checkout_debits_once`, its parent a `checkout` snapshot, integer `pre`/`post` `balance`/`order_count` and `input.amount`, `post.order_count == pre.order_count + 1`, result `expected == pre.balance - input.amount` and `actual == post.balance`, route `/checkout`, status 200, `validate_fixture` bounds; `amount` only from `input.amount`; the failed-checkout branch unchanged
    - `tests/unit/test_analysis.py` (extended): generic fallback for a non-checkout operation (inventory snapshot + VIOLATED result) names the invariant, expected, actual and cites both ids; VIOLATED fallback for the demo buggy events; a result whose parent is absent → existing fallback; existing non-atomic-debit and insufficient-evidence cases unchanged; debit `derive_fixture` gives `{500000, 150000, 0}` for the demo buggy events and `None` for an incomplete trace, no snapshot, no `VIOLATED` debit result, a result with another or missing parent, two conflicting debit results, `expected`/`actual` that disagree with the snapshot/input, `post.order_count` not `pre + 1`, route ≠ `/checkout`, status ≠ 200, non-int `input.amount` and out-of-range values
    - `tests/property/test_investigation_props.py`: `prop_amount_from_input` (arbitrary `post.balance` never changes `amount`; removing any 5.2 evidence, adding a conflicting result or perturbing `expected`/`actual` gives `None`)
    - **Property 5: CP-5 Amount comes from inputs**
    - _Requirements: 5.1, 5.2, 5.3, 5.6_
  - [x] 5.3 Validate structured violations at ingestion; wire `supported_invariant`, generation by invariant and verification by invariant
    - `api/incidents.py` (this task owns ingestion/incident detection): `trigger_of` returns `invariant_violation` only for a Legacy_Violation (no `result` key, today's behavior) or `confirmed_violation(payload)`; any other `invariant_violation` payload is stored and opens no incident
    - `api/investigation.py`: `INVARIANT_TEXT`, `supported_invariant`; `generate_test` reads the incident's `invariant_id` and returns 422 `unsupported_invariant` when `body.invariant_id != supported_invariant(...)` (covers ids outside `TEMPLATES` and a mismatching valid id), `derive_fixture` and `render` by `body.invariant_id`, stored `invariant_id`; `run_variant` Job_Spec `invariant = art.invariant_id`; `classify(..., art.invariant_id)`; `get_investigation` selects `incidents.invariant_id`; `api/schemas/investigation.py`: `ArtifactView.invariant_id` and `Investigation.supported_invariant` literals
    - `tests/integration/test_invariant_incidents.py` (new, real PostgreSQL): HTTP 200 `VIOLATED` batch opens one incident with trigger `invariant_violation` and that `invariant_id`; valid success with `PASS` and an `INSUFFICIENT_EVIDENCE` result open none; malformed structured `invariant_violation` payloads (`result` `PASS`, non-int or out-of-range `expected`/`actual`, non-empty `missing`, missing `invariant_id`) are stored and open none; a Legacy_Violation posted as `report_invariant_violation` writes it (no `result` key) opens one incident with its `invariant_id`, as today; `supported_invariant` is `checkout_debits_once` for that incident, `failed_checkout_keeps_balance` for an `http_5xx` incident and `null` for another invariant id; generate 201 with `render(fx, "checkout_debits_once")` and hashes; `unsupported_invariant` (unknown id, and `failed_checkout_keeps_balance` requested for a `checkout_debits_once` incident and vice versa) and `insufficient_evidence` (including a contradictory result) store no artifact and leave analysis readable; verify with `python -m replay` as a background subprocess gives `VERIFIED`; project B cannot attach Result_Events to A's traces or read A's invariant incidents (404 same body as unknown id) and A's rows are unchanged
    - `tests/property/test_incident.py` (extended): `prop_violation_single_incident` with Result_Events, Legacy_Violations and malformed structured payloads in the generated scenarios
    - `tests/security/test_leakage.py` (extended): `SEEDED-SECRET-<n>` in `pre`, `post` and `inputs` appears in no stored event, API response or captured log
    - **Property 4: CP-4 One incident per violated trace**
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.4, 5.1, 5.2, 5.5, 6.2, 7.5, 9.2, 9.5_

### Phase 5 — Compose, dashboard, E2E, docs

- [x] 6. Compose sandbox image
  - [x] 6.1 Extend the image self-check for the second template
    - No change to `docker-compose.yml` or sandbox limits; rebuild `replay-sandbox` so the bundled `checkout_v1.py`, `replay.py` and services match the repo
    - `tests/e2e/test_compose_isolation.py` (extended): a `checkout_debits_once` self-check job via `docker compose exec replay-sandbox python -m replay --once` yields `status: ran`, `code_sha256` equal to the host hashes of both `service.py` files, and `test_hash` equal to the host `render(fx, "checkout_debits_once")` hash; existing isolation checks unchanged
    - _Requirements: 6.1, 6.5_

- [x] 7. Dashboard
  - [x] 7.1 Add the double-charge playground option, invariant evidence, labels and `supported_invariant` wiring
    - `lib/types.ts`, `app/api/demo/trigger/route.ts` (`oneOf` adds `double_charge`), `lib/poll.ts` (`needsIncident`, `pollTrace(variant)`), `components/DemoPanel.tsx`, `lib/invariants.ts` (new), `components/InvariantEvidence.tsx` (new), `components/TraceExplorer.tsx`, `components/IncidentHeader.tsx`, `components/InvestigationPanel.tsx` as in the design; Visual Redesign V2 layout and text-only rendering kept
    - `components/DemoPanel.tsx`: `overcharge(result, SCENARIO.price)`; `ResultCard` shows "HTTP 200 · order created · charged Rp 300,000 — Rp 150,000 more than the price" from the response only; `outcome`/`consequence` unchanged
    - `lib/diff.ts`, `components/StateCorruption.tsx`, `components/TraceExplorer.tsx`, `app/traces/[id]/page.tsx`, `app/incidents/[id]/page.tsx`: tightened `detectCorruption` (integer `balance` and `order_count` on both sides), new `failedCheckoutEvidence(events, completeness)` (complete trace, one `checkout` snapshot, last `request_end` status ≥ 500), `StateCorruption` rendered only when both hold; pages pass `completeness`; otherwise the neutral `StateDiff` only
    - `components/VerificationPanel.tsx`: `balanceEvidence` expected by `test.invariant_id` (`initial_balance`, or `initial_balance - amount`), strict `test.id === v.test_artifact_id`; `assertionBalances` also parses `assert <int> == (<int> - <int>)`; `buggyActual` only when the parsed expected equals the computed one; heading and "Expected" note per invariant
    - Vitest: `lib/invariants.test.ts` and `components/InvariantEvidence.test.tsx` (new): parsing skips malformed payloads, non-safe integers shown as "—", labels `Violated`/`Passed`/`Insufficient evidence`, difference shown only for integer values, "Snapshot at step N" calls `onSelect`, insufficient evidence shows no violation callout, a `<script>` string renders as text; `lib/poll.test.ts`, `components/DemoPanel.test.ts`, `components/InvestigationPanel.test.tsx`, `app/api/demo/trigger/route.test.ts` (extended): `needsIncident` table, `double_charge` allowed, generate request carries `supported_invariant`, `null` → Approve/Generate disabled with "Replay not supported for this invariant"; IncidentHeader shows `HTTP 200 · Business invariant violated`
    - Vitest (7.7 to 7.9): `DemoPanel.test.ts` `overcharge` property (non-null iff status < 500, orders > 0 and charged > price; `extra = charged - price`) plus the 500000 → 200000 example and the text above; `lib/diff.test.ts` visual-redesign Property 5 model tightened (integers on both sides, `order_count` required) and `failedCheckoutEvidence` cases (incomplete trace, no checkout snapshot, status 200, missing `order_count` → no callout; the failed-checkout buggy trace → callout); `InvestigationPanel.test.tsx` `balanceEvidence`: failed-checkout cases unchanged, debit artifact gives expected 350000 and buggy actual 200000 from the line recorded in 3.2, another artifact's verification, an unknown invariant or a mismatched parsed expected give `null`
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9_

- [x] 8. End-to-end journeys
  - [x] 8.1 Write the Playwright double-charge journey beside the existing failure journey
    - `apps/dashboard/e2e/invariant.spec.ts` (new) against Compose with no LLM key: `/demo` double charge on buggy → incident with "Business invariant violated", InvariantEvidence expected 350000 / actual 200000; analyze → "Rule-based fallback" naming `checkout_debits_once`; approve, generate, verify → buggy "Failed as expected", fixed "Passed", `VERIFIED`; double charge on fixed → complete trace with `Passed` and no incident; no `bbk_`/`bbr_` string in any browser response
    - The existing `apps/dashboard/e2e/investigation.spec.ts` (failed-checkout journey) runs unchanged as the second verification journey
    - _Requirements: 4.4, 6.4, 7.1, 7.2, 7.3, 7.5_

- [x] 9. Documentation
  - [x] 9.1 Document reusable vs adapter-bound parts
    - `README.md`: the reusable / adapter-bound table from the design, the rule grammar with the inventory example, the `checkout.input` schema, the `double_charge` scenario, and that only the two checkout Supported_Invariants can be replayed
    - `docs/kiro-usage.md`: one entry for this spec (prompt, decisions, artifacts, outcome)
    - _Requirements: 9.6_

- [x] 10. Final checkpoint - Full suites
  - Ensure all tests pass, ask the user if questions arise.
  - Run `ruff check`, `ruff format --check`, `mypy --strict`, the full Python suite (unit, property, integration, security), `npx vitest run`, Playwright and `tests/e2e/test_compose_isolation.py` against Compose; confirm `git diff` touches only the existing test files listed in the Notes.
  - _Requirements: 9.5_

## Notes

- All tasks are required; there are no optional tasks. Implementation sub-tasks: 1.1, 1.2, 2.1, 3.1, 3.2, 5.1, 5.2, 5.3, 6.1, 7.1, 8.1, 9.1 (12 total), plus checkpoints 4 and 10.
- Property tests carry `# Feature: business-invariant-engine, Property N: <title>`. CP-1, CP-2, CP-3, CP-8 live in `tests/property/test_sdk_invariants.py`; CP-5 and CP-6 in `tests/property/test_investigation_props.py`; CP-4 in `tests/property/test_incident.py`; CP-7 in `tests/property/test_overview.py`. Tasks writing the same file sit in different waves.
- Existing tests changed on purpose, and no others:
  - `tests/unit/test_checkout_instrumented.py` and `tests/integration/test_vertical_slice.py`: the failure-path snapshot payload gains `"input": {"amount": 150000}` because the demo now passes `inputs`.
  - `tests/integration/test_demo_trigger.py`: `OUTCOMES` gains the `double_charge` rows; success-trace event counts gain one `invariant_check` event where counted.
  - `tests/unit/test_checkout_service.py`, `tests/unit/test_checkout_db.py`, `tests/unit/test_demo.py`: new double-charge cases.
  - `tests/unit/test_checkout_v1.py`, `tests/unit/test_checkout_v1_verdict.py`, `tests/unit/test_analysis.py`: new cases only.
  - `tests/property/test_investigation_props.py`: `test_prop_verified_requires_match` generators share `code_sha256` for VERIFIED pairs; CP-5 added.
  - `tests/integration/test_migrations.py`: the new CHECK and `0004` round trip.
  - `tests/integration/test_investigation_api.py`: only where it compares the full investigation body, which gains `supported_invariant`.
  - `tests/integration/test_activity.py`, `tests/property/test_overview.py`, `tests/property/test_incident.py`, `tests/security/test_leakage.py`, `tests/e2e/test_compose_isolation.py`: new cases.
  - Dashboard: `lib/poll.test.ts`, `components/DemoPanel.test.ts`, `components/InvestigationPanel.test.tsx`, `app/api/demo/trigger/route.test.ts`: new cases only.
  - `apps/dashboard/lib/diff.test.ts`: intentional intent change of "Feature: visual-redesign, Property 5: detectCorruption is exact": the model now requires integer `balance` and `order_count` on both sides (absent `order_count` is no longer corruption); the checkout examples keep their results.
  - `tests/property/test_incident.py`, `tests/integration/test_invariant_incidents.py`: Legacy_Violation compatibility is asserted, not changed; any existing test posting `invariant_violation` without `result` must still open an incident unmodified.
- Never modified: `examples/checkout-demo/regression/test_failed_checkout_keeps_balance.py`, `tests/unit/test_regression_outcome.py`, `tests/unit/test_replay_runner.py`, existing migrations `0001` to `0003`, `apps/dashboard/e2e/investigation.spec.ts`.
- Integration tests use `postgresql+asyncpg://blackbox:blackbox_test@localhost:55432/blackbox_test`. Never connect to or modify the native PostgreSQL on port 5432.
- Run Hypothesis with the `dev` profile locally (50 examples); CI uses `ci` (200). During tasks run only the targeted tests; the full suite runs at task 10.
- Use the `dev` Hypothesis profile; do not weaken existing assertions; defer noncritical work and report it in the task summary.
- Invariant mismatch on generate returns 422 `unsupported_invariant` (existing code); no new error code.
- The host proofs (2.1 regression subprocess, 3.2 `python -m replay`) need no Docker. Docker checks (6.1, 8.1) run pre-release against Compose.
- `failed_checkout_keeps_balance` stays template-only and is not registered as a live rule, so the failure scenario keeps trigger `http_5xx`.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1"] },
    { "id": 3, "tasks": ["3.1"] },
    { "id": 4, "tasks": ["3.2"] },
    { "id": 5, "tasks": ["4"] },
    { "id": 6, "tasks": ["5.1", "5.2"] },
    { "id": 7, "tasks": ["5.3"] },
    { "id": 8, "tasks": ["6.1", "7.1"] },
    { "id": 9, "tasks": ["8.1", "9.1"] },
    { "id": 10, "tasks": ["10"] }
  ]
}
```
