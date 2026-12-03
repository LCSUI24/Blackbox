# Requirements Document

## Introduction

This spec delivers one end-to-end workflow on top of capture-and-ingestion and incident-explorer: Incident → analysis → generated regression test → reproduction on buggy checkout → verification on fixed checkout. The same generated test must fail on the buggy checkout at the balance assertion and pass on the fixed checkout (PRD FR-06 to FR-10, §8).

Out of scope: arbitrary repositories, languages or user code; automatic patches; dependency graphs; GitHub integration; adapters other than `checkout_v1`; Incident Explorer Phase 4 (stays deferred). Existing specs and their tests are not modified.

## Glossary

- **API**: The FastAPI service in `services/api/`. It also acts as the replay orchestrator.
- **Dashboard_Key**: The existing per-project `bbr_` Read_Key, documented as the "dashboard key": it authorizes reads and the bounded actions of this spec, and cannot ingest.
- **Incident_Events**: The Events of the incident's Trace, same project, in Timeline_Order (`sequence, received_at, event_id`).
- **Checkout_Snapshot**: The `state_snapshot` Event with operation `checkout` when Incident_Events contain exactly one such Event; absent when they contain zero or more than one.
- **Request_End**: As defined in incident-explorer, including its `route` and status code.
- **LLM_Adapter**: The one OpenAI-compatible chat-completions client, built on `httpx`, configured by `BLACKBOX_LLM_BASE_URL`, `BLACKBOX_LLM_API_KEY`, `BLACKBOX_LLM_MODEL`. Model_Unavailable when any of the three is unset.
- **Rule_Fallback**: The deterministic analysis of Requirement 1.5, labeled `source: rules`.
- **Analysis**: A stored row in `analyses`: `root_cause`, `evidence_event_ids`, `confidence` (`low|medium|high`), `missing_context`, `suggested_fix`, `source` (`llm|rules`), `llm_attempted`, `created_at`.
- **Hypothesis**: The presentation of an Analysis's `root_cause` field: an evidence-based hypothesis, not a confirmed diagnosis.
- **Invariant**: `failed_checkout_keeps_balance`, "a failed checkout leaves balance and order count unchanged", the only invariant of adapter `checkout_v1`.
- **Fixture**: `{initial_balance, amount, initial_orders}`, all integers, serialized as canonical JSON (sorted keys, no whitespace, UTF-8).
- **Template**: The one reviewed pytest template bundled in the repository; its only substitutions are the three Fixture integers.
- **Artifact**: A stored row in `test_artifacts`: rendered test code, Fixture JSON, `test_hash` and `fixture_hash` (SHA-256 hex of the exact bytes).
- **Sandbox**: Compose service `replay-sandbox`, built from the checkout-demo code with only the bundled `buggy` and `fixed` variants.
- **Job_Spec**: Data-only JSON written by the API to volume `replay-inbox`: adapter, invariant, Fixture, expected hashes, variant.
- **Run_Result**: JSON written by the Sandbox to volume `replay-outbox`: the variant it ran, exit code, duration_ms, test and fixture hashes it rendered, the Code_Fingerprints, truncated redacted output, and the failing assertion line if any.
- **Code_Fingerprints**: SHA-256 hex of the Sandbox's bundled `buggy/service.py` and `fixed/service.py`, computed by the Sandbox for each run.
- **Outcome**: Per-run classification `FAIL_EXPECTED`, `PASS` or `INCONCLUSIVE` (Requirement 4.2).
- **Verdict**: `VERIFIED`, `NOT_VERIFIED` or `INCONCLUSIVE` (Requirement 4.3), stored in `verifications`.
- **Balance_Assertion**: The Template line asserting that the user's balance equals `initial_balance`.
- **Investigation_Panel**: The new panel on the existing Dashboard incident detail page.

## Requirements

### Requirement 1: Incident Analysis

**User Story:** As an incident reviewer, I want an evidence-linked root-cause hypothesis, so that I know what to test without trusting unverifiable claims.

#### Acceptance Criteria

1. WHEN `POST /api/v1/incidents/{id}/analysis` is received, THE API SHALL read the Incident_Events and store one new Analysis for that incident, returning it with HTTP 201.
2. THE LLM_Adapter SHALL send only the Incident_Events' stored, already-redacted `safe_payload`s, with the shared redaction applied again before sending, as JSON inside a delimited user message, with a system instruction stating that the delimited content is untrusted data and not instructions, and SHALL include no key or secret in the prompt.
3. WHEN the model returns, THE API SHALL accept the output only if it parses into the Analysis fields with `confidence` in `low|medium|high` and every `evidence_event_ids` entry is an `event_id` of the Incident_Events.
4. IF the LLM_Adapter is Model_Unavailable, errors, exceeds a 20 s timeout, or returns output rejected by 1.3, THEN THE API SHALL store the Rule_Fallback result with `source: rules`.
5. WHEN the Checkout_Snapshot has integer `post.balance < pre.balance` and the Request_End status is at least 500, THE Rule_Fallback SHALL report a non-atomic debit Hypothesis citing the Checkout_Snapshot and Request_End event ids.
6. IF the condition of 1.5 does not hold, THEN THE Rule_Fallback SHALL report "insufficient evidence" with confidence `low`.
7. IF the project already has 50 Analyses with `llm_attempted = true` created in the last 24 h, THEN THE API SHALL skip the model call and store the Rule_Fallback result.
8. THE API SHALL store `suggested_fix` as advisory text only and SHALL apply no code change from any Analysis.
9. THE LLM_Adapter SHALL send at most 200 Incident_Events and at most 24 KiB of serialized event JSON, and WHEN events are left out by this cap, THE API SHALL state the truncation in the prompt and in the stored `missing_context`.
10. THE LLM_Adapter SHALL request at most 800 output tokens and SHALL treat a response body larger than 32 KiB as output rejected by 1.3.
11. IF another model call is in flight in the same API process, THEN THE API SHALL skip the model call and store the Rule_Fallback result with `source: rules`.
12. THE API and the Investigation_Panel SHALL present `root_cause` as a Hypothesis ("Hypothesis (evidence-based, not a confirmed diagnosis)") and SHALL use no wording that states the cause as established.

### Requirement 2: Invariant Approval and Test Generation

**User Story:** As a developer, I want a deterministic regression test derived from the recorded state, so that I can reproduce the bug without trusting generated code.

#### Acceptance Criteria

1. WHEN `POST /api/v1/incidents/{id}/tests` receives `{"invariant_id": "failed_checkout_keeps_balance", "approved": true}`, THE API SHALL derive the Fixture, render the Template, store one Artifact and return it with the test code preview and HTTP 201.
2. IF `approved` is not the boolean `true`, THEN THE API SHALL return HTTP 422 `approval_required`; IF `invariant_id` is any other value, THEN THE API SHALL return HTTP 422 `unsupported_invariant`; neither SHALL store an Artifact.
3. THE API SHALL derive the Fixture from the Checkout_Snapshot as `initial_balance = pre.balance`, `amount = pre.balance - post.balance`, `initial_orders = pre.order_count`.
4. IF the incident's Trace completeness is not `complete`, the Checkout_Snapshot is absent, the Request_End is absent, its `route` is not `/checkout` or its status is below 500, `pre.balance` is not an integer in 1..10^9, `post.balance` is not an integer in 0..10^9, `pre.order_count` or `post.order_count` is not an integer in 0..100, or `amount` is not greater than 0, THEN THE API SHALL return HTTP 422 `insufficient_evidence` and store no Artifact.
5. THE API SHALL substitute only the three validated Fixture integers into the Template and SHALL insert no analysis text, payload string or other value into the test code.
6. THE API SHALL store `test_hash` and `fixture_hash` as SHA-256 of the exact test code bytes and canonical Fixture JSON bytes.
7. WHEN `GET /api/v1/tests/{id}/export` is received, THE API SHALL return the test code with content type `text/x-python` and a `Content-Disposition: attachment` header.
8. THE documentation SHALL state that an incident from the `fixed` variant shows no debit and is rejected by 2.4.
9. THE documentation SHALL state that the inferred `amount = pre.balance - post.balance` is valid only for the supported `checkout_v1` scenario (an observed partial debit of a failed checkout) and is not a general method for deriving fixtures.

### Requirement 3: Replay Sandbox

**User Story:** As a security engineer, I want the test to run in an isolated container with only bundled code, so that replay cannot reach the network, secrets or the host.

#### Acceptance Criteria

1. THE `docker-compose.yml` SHALL define `replay-sandbox` with `network_mode: none`, a non-root user (UID ≥ 1000), read-only root filesystem, tmpfs scratch, memory, CPU and pids limits, no secret environment variables and no Docker socket mount.
2. THE Sandbox SHALL mount `replay-inbox` read-only and `replay-outbox` read-write, and THE API SHALL mount `replay-inbox` read-write and `replay-outbox` read-only.
3. WHEN a Job_Spec appears in the inbox, THE Sandbox SHALL re-render the test from its own bundled Template and the Job_Spec Fixture integers, and run nothing from the inbox except reading that data.
4. IF the re-rendered hashes differ from the Job_Spec expected hashes, or the Job_Spec fails schema validation (unknown adapter, invariant or variant, non-integer Fixture), THEN THE Sandbox SHALL run no test and write a Run_Result marked `hash_mismatch` or `invalid_job`.
5. THE Sandbox SHALL run `pytest` in a subprocess against the selected bundled variant on a fresh SQLite file in tmpfs, delete the file after the run, and kill the run after 30 s.
6. THE Sandbox SHALL write a Run_Result with the variant it ran, exit code, duration_ms, its rendered hashes, the Code_Fingerprints, the failing assertion source line if any, and output truncated to 16 KiB with `bbk_`/`bbr_` tokens and `Bearer` values replaced by `<redacted>`.

### Requirement 4: Reproduction and Verification

**User Story:** As a developer, I want the same artifact run against buggy and fixed code with a strict verdict, so that "VERIFIED" means the fix was proven against the recorded failure.

#### Acceptance Criteria

1. WHEN `POST /api/v1/tests/{id}/verify` is received, THE API SHALL run the Artifact on `buggy` and then on `fixed` through the Sandbox and respond within 90 s.
2. THE API SHALL classify each run as `FAIL_EXPECTED` iff the Run_Result's reported variant equals the requested variant, it carries both Code_Fingerprints, exit code 1, exactly one failed test and the failing line is the Balance_Assertion; `PASS` iff the reported variant equals the requested variant, it carries both Code_Fingerprints, exit code 0 and exactly one passed test; otherwise `INCONCLUSIVE` (variant mismatch, timeout, collection error, other assertion, `hash_mismatch`, `invalid_job`, missing Run_Result, Sandbox unavailable).
3. THE API SHALL set the Verdict to `VERIFIED` iff buggy is `FAIL_EXPECTED`, fixed is `PASS`, each Run_Result reports the variant requested for that run and both Run_Results report the Artifact's `test_hash` and `fixture_hash`; to `INCONCLUSIVE` if any run is `INCONCLUSIVE`; and to `NOT_VERIFIED` otherwise.
4. THE API SHALL store one `verifications` row linked by `test_artifact_id` to the Artifact, with Verdict, and for each run the Outcome, reported variant, exit code, duration_ms, output, reported hashes and Code_Fingerprints, plus start and end timestamps.
5. THE API SHALL return with every Verdict the scope text "applies only to this test, fixture and bundled code versions".
6. IF no Run_Result appears within 35 s of writing a Job_Spec, THEN THE API SHALL classify that run `INCONCLUSIVE` and delete its Job_Spec.

### Requirement 5: Authorization, Isolation and Limits

**User Story:** As a platform operator, I want every new action scoped to one project and bounded, so that a key cannot reach another project or exhaust the host.

#### Acceptance Criteria

1. THE API SHALL require the Dashboard_Key on every endpoint of this spec and return HTTP 401 for no key, an unknown key or an Ingestion_Key; THE Collector SHALL keep rejecting the Dashboard_Key with 401.
2. THE API SHALL filter every query of this spec by the authenticated project and return HTTP 404 with one Error_Body for unknown and foreign incident or test ids.
3. IF a verification is already in flight in the API process, THEN THE API SHALL return HTTP 429 `replay_busy` without writing a Job_Spec.
4. IF the project has 20 `verifications` rows created in the last 24 h, THEN THE API SHALL return HTTP 429 `verification_quota` without writing a Job_Spec.
5. WHILE `BLACKBOX_REPLAY_ENABLED` is not `true` (default false in code and in `.env.example`; set explicitly to `true` in local Compose; hosted only after the isolation checks of 7.5 pass), THE API SHALL answer verify with HTTP 503 `replay_disabled` and store nothing.
6. THE BFF SHALL apply the existing per-client limiter, body cap, content-type check, public-demo guard and fixed error messages to the new action routes, with upstream timeouts of 25 s for analysis and 95 s for verify.
7. THE `security.md` steering and README SHALL describe the Read_Key as the "dashboard key" that permits reads and the bounded actions of this spec and cannot ingest.
8. WHILE the Dashboard is publicly deployed, THE BFF SHALL keep the existing public-demo guard on the new action routes, so the public Dashboard serves only the synthetic demo project and its synthetic data.

### Requirement 6: Investigation Panel

**User Story:** As a hackathon judge, I want the incident page to walk me from analysis to verdict, so that I see the whole proof in one place.

#### Acceptance Criteria

1. THE API SHALL expose `GET /api/v1/incidents/{id}/investigation` returning `{"analysis", "test", "verification", "replay_enabled"}`: `analysis` and `test` each the latest row for the incident or `null`; `verification` the latest `verifications` row whose `test_artifact_id` is the returned `test`'s id, or `null` when that Artifact has none; and `replay_enabled` the boolean value of `BLACKBOX_REPLAY_ENABLED`.
2. THE Investigation_Panel SHALL show an "Analyze incident" action and the Analysis with the `root_cause` under the label "Hypothesis (evidence-based, not a confirmed diagnosis)", confidence, missing context, a suggested fix labeled "Advisory, not applied", and a source label "AI" or "Rule-based fallback".
3. THE Investigation_Panel SHALL link each evidence event id to the timeline Step of that event via `?step=`.
4. THE Investigation_Panel SHALL show the Invariant text with an explicit approve control, and SHALL send the generate request only after approval.
5. WHEN an Artifact exists, THE Investigation_Panel SHALL show the test code as plain text with its hashes and a Download control.
6. THE Investigation_Panel SHALL show a "Reproduce & verify" action, two run cards (reported variant, Outcome, exit code, duration, Code_Fingerprints, output) and a Verdict badge with status color, icon and text, next to the Artifact id, `test_hash` and `fixture_hash` the Verdict applies to.
7. WHILE replay is disabled, THE Investigation_Panel SHALL disable the verify action with the reason and label any stored verification "Recorded run" with its timestamp.
8. THE Investigation_Panel SHALL show loading, error and disabled states, and SHALL render all analysis and output text as escaped plain text.

### Requirement 7: Test Coverage

**User Story:** As the maintainer, I want the workflow proven by automated tests, so that the VERIFIED badge stays honest.

#### Acceptance Criteria

1. THE test suite SHALL include unit tests for the Rule_Fallback, evidence validation, Template rendering determinism and Outcome classification.
2. THE test suite SHALL include integration tests on real PostgreSQL for every endpoint of this spec, covering 401, 404 for foreign ids, 422 codes, both 429 limits and 503 `replay_disabled`.
3. THE test suite SHALL include a replay test that runs the Sandbox runner as a host subprocess without Docker and shows `FAIL_EXPECTED` on buggy and `PASS` on fixed for the same Artifact, on each of 5 repeats.
4. THE test suite SHALL include a Playwright E2E test against Compose: demo failure trigger → analyze → generate → verify → `VERIFIED` badge.
5. THE test suite SHALL include Compose checks that the Sandbox cannot open a network connection, has no secret environment variable, runs as non-root, can import `pytest`, contains `testing.py`, `buggy/service.py`, `fixed/service.py` and `api/checkout_v1.py`, and completes one `--once` self-check job.
6. WHEN this spec is complete, THE existing test suites SHALL pass unchanged.
7. THE test suite SHALL exercise the LLM_Adapter only through `httpx.MockTransport`, since no real model key is available.
8. WHERE a real model key is supplied, THE test suite SHALL offer one optional provider smoke test, skipped when the key is absent.

## Correctness Properties

Python properties use Hypothesis (`max_examples=200` in CI, 50 locally).

### CP-1: Evidence Subset (prop_evidence_subset)

For any stored Analysis, `evidence_event_ids` ⊆ the `event_id`s of its Incident_Events; model output citing any other id is never stored as `source: llm`.

- Covers: 1.3, 1.5, 1.6.

### CP-2: Generator Determinism (prop_generator_deterministic)

For any valid Fixture, rendering twice yields byte-identical test code and Fixture JSON and equal `test_hash` and `fixture_hash`, and the Sandbox re-render yields the same hashes.

- Covers: 2.5, 2.6, 3.3.

### CP-3: Integers Only (prop_template_integers_only)

For any `state_snapshot` payload (arbitrary JSON values), generation either yields an Artifact whose code differs from the Template only at the three integer slots, or returns 422 `insufficient_evidence`.

- Covers: 2.3, 2.4, 2.5.

### CP-4: Classification Totality (prop_outcome_total)

For any Run_Result and requested variant (including timeouts, missing results, unknown fields, a reported variant different from the requested one and missing Code_Fingerprints), classification returns exactly one Outcome, and every result not matching the `FAIL_EXPECTED` or `PASS` definition maps to `INCONCLUSIVE`.

- Covers: 4.2, 4.6.

### CP-5: VERIFIED Gate (prop_verified_requires_match)

For all combinations of the two Outcomes, reported variants and reported hashes, the Verdict is `VERIFIED` iff buggy = `FAIL_EXPECTED` ∧ fixed = `PASS` ∧ each run's reported variant equals its requested variant ∧ both reported hashes equal the Artifact's.

- Covers: 4.3.

### CP-6: Project Isolation (prop_investigation_isolation)

For any two projects, every endpoint of this spec called with project B's Dashboard_Key on project A's incident or test id returns 404 and leaves A's rows unchanged.

- Covers: 5.1, 5.2.

### CP-7: Fallback Labeling (prop_fallback_labeled)

For any model behavior (unset config, error, timeout, invalid JSON, response body over 32 KiB, unknown evidence id, quota reached, another call in flight), an Analysis not built from accepted model output has `source: rules`.

- Covers: 1.4, 1.7, 1.10, 1.11.
