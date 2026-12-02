# BlackBox — Product Requirements Document
**Rewind. Reproduce. Repair.**

Version 1.0 | 27 November 2026 | Kiroween 2026 — Frankenstein | Proposed MVP

## 1. Vision, problem and users
BlackBox is a state-aware incident reconstruction and verification platform. It combines application instrumentation, event timelines, AI-assisted evidence analysis, regression-test generation and isolated replay. Its core promise: turn a recorded failure into a reproducible test and verify a developer-approved fix.

A stack trace alone may not reveal incorrect business state. Developers manually gather evidence, reconstruct preconditions, reproduce bugs and check fixes. BlackBox connects these steps. Primary users are backend developers and small engineering teams using FastAPI; secondary users are QA engineers and reviewers.

Positioning hypothesis: invariant-driven incident-to-test with reproducibility evidence and paired before/after runs. Existing tools including Sentry Seer already analyze errors and propose fixes; do not claim universal replay or market uniqueness.

## 2. Scope and goals
- P0: Python SDK with request capture and explicit state hooks; authenticated ingestion; incident timeline and state inspector; evidence-linked AI hypothesis or labeled rule-based fallback; template-based pytest generation; isolated checkout replay; before/after verification; safe synthetic demo; documentation and tests.
- P1: dependency graph, downloadable reproduction bundle, second scenario, frontend events, optional OpenTelemetry bridge.
- P2: more frameworks, generic fixture adapters, multi-tenant workspaces, GitHub/CI integration and patch proposals.
- Excluded: arbitrary production database restoration, unrestricted execution of generated code, automatic production repair, real payments, arbitrary uploaded repositories, universal deterministic replay.

Targets (not measured results): 5/5 repeat runs reproduce the expected invariant failure on buggy code and pass on fixed code; zero seeded secrets in captured events or model input; stable timeline ordering and duplicate handling; replay under 30 seconds on documented hardware; dashboard seeded incident load under 2 seconds p95; fresh local setup under 10 minutes excluding downloads. Report measured results and deviations.

## 3. Flagship journey
1. Developer installs SDK in bundled FastAPI checkout demo and configures safe field allowlist and explicit state hooks.
2. Synthetic user with Rp500,000 checks out for Rp150,000. Buggy version commits debit before deterministic order insert failure. HTTP 500 is returned, balance becomes Rp350,000, no order exists.
3. Collector correlates request, state events and error; creates incident. Developer inspects debit commit and subsequent failure.
4. AI suggests missing atomic transaction, with cited event IDs and missing context. Developer approves invariant: failed checkout must leave balance and order count unchanged.
5. Generator renders reviewed pytest template and sanitized fixture. Replay against buggy code fails expected balance assertion.
6. Developer reviews proposed patch or selects bundled fixed code. Same test and fixture run against fixed version: HTTP 500 remains expected, balance Rp500,000, no order, test passes.
7. Dashboard shows side-by-side proof, test/fixture hashes, versions and export. VERIFIED applies only to this scenario and version.

## 4. Functional requirements
| ID | Priority | Requirement / acceptance criteria |
|---|---|---|
| FR-01 | P0 | SDK middleware records trace ID, route template, method, duration, status and sanitized exception; capture failure never changes original app response. |
| FR-02 | P0 | Explicit state hooks capture allowlisted pre/post state and named operations with sequence and schema; missing data marked incomplete. |
| FR-03 | P0 | Ingestion validates project key and schema, rejects invalid payload, deduplicates event IDs, enforces limits and redaction before persistence. |
| FR-04 | P0 | Configured error/invariant failure creates one incident per trace; late events update it without duplicates. |
| FR-05 | P0 | Timeline supports event selection, stable order, status and before/after state inspection; show incomplete trace warnings. |
| FR-06 | P0 | Analysis provides hypothesis, evidence IDs, confidence label, missing context; reject unknown IDs. If model unavailable use labeled rules. |
| FR-07 | P0 | For supported checkout adapter generate deterministic pytest and fixture from approved invariant; preview and export. Unsupported schemas explicitly rejected. |
| FR-08 | P0 | Isolated replay resets fixture, injects deterministic failure, runs approved test for allowed version; records exit status, logs, hash and duration. |
| FR-09 | P0 | VERIFIED only when same test/fixture fails expected invariant on buggy version and passes fixed version; timeout/unrelated error is INCONCLUSIVE. |
| FR-10 | P0 | Reviewer can trigger synthetic incident, inspect, generate and verify; public UI cannot run arbitrary commands/code. |
| FR-11 | P0 | SDK drops unapproved fields, server revalidates, retention and auth tested; synthetic data only in public demo. |
| FR-12 | P1 | Render observed dependency graph and export sanitized bundle; no invented relationships. |

## 5. UX requirements
Overview: incidents, status, synthetic failure trigger. Incident detail: three-pane timeline, state/event inspector, AI hypothesis; separate observed facts, inference and missing context. Replay studio: fixture preview, invariant selector, generated test preview, Run buggy/Run fixed, progress and logs. Verification: balance/order count, version and hashes, results comparison, export. Settings: SDK setup and redaction guidance.

Dark developer-tool UI, accessible contrast and keyboard navigation; labels alongside status colors. Explicit empty, loading, incomplete evidence, model unavailable and timeout states.

## 6. Architecture and technology
Flow: instrumented FastAPI demo -> Python SDK -> authenticated HTTPS collector -> PostgreSQL -> FastAPI incident API -> Next.js dashboard. API -> LLM/rule adapter -> validated analysis -> test template. API -> durable jobs table -> isolated replay worker -> disposable fixture database -> result -> dashboard.

| Layer | Technology |
|---|---|
| SDK | Python, FastAPI middleware, contextvars, explicit record_event/capture_state, bounded non-blocking batch queue |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic; REST and polling |
| Storage | PostgreSQL for telemetry/jobs; isolated SQLite fixtures for demo app |
| Frontend | Next.js, TypeScript, Tailwind; optional React Flow |
| AI | Provider-agnostic LLM adapter with validated JSON, labeled deterministic fallback |
| Replay | Pytest, fixed templates, isolated Docker runner, no outbound network, read-only code, non-root, resource limits |
| Deployment | Docker Compose, Coolify or equivalent; private DB and separate worker; no internet-facing Docker socket |
| Tests | Pytest, Hypothesis, frontend unit tests and Playwright smoke test |

No Kafka, Redis, Kubernetes or mandatory OpenTelemetry in P0. Polling and durable PostgreSQL jobs table adequate for demo scale. Document dropped events; do not promise lossless telemetry. Runtime model API costs are separate from Kiro coding credits unless explicitly confirmed.

## 7. Data model and API
Event contract: schema_version, project_id (bound by server key), trace_id, event_id UUID, sequence per trace, recorded_at UTC, type, operation, status, safe_payload, optional parent_event_id. Types: request_start, domain_event, state_snapshot, exception, request_end. Sequence is atomic within supported single-process trace; distributed causal ordering not guaranteed. Deduplicate project_id + event_id; show gaps/late arrivals.

Entities: projects(id, key_hash, name); traces(id, project_id, timestamps, status, completeness); events(id, trace_id, sequence, type, operation, safe_payload); incidents(id, trace_id, status, invariant_id); analyses(id, incident_id, source, hypothesis, evidence_ids, confidence, missing_context); test_artifacts(id, incident_id, template_version, fixture_json, fixture_hash, test_hash); replay_jobs(id, artifact_id, code_version, state, outcome, exit_code, duration_ms, sanitized_log); verifications(id, incident_id, buggy_job_id, fixed_job_id, verdict). Foreign keys, ownership, uniqueness, index trace_id/sequence. Proposed defaults: max 32 KB/event, 7-day telemetry retention.

REST /api/v1 endpoints:
- POST /events/batch: SDK key, validated idempotent events.
- GET /incidents; GET /incidents/{id}: incident and ordered evidence.
- POST /incidents/{id}/analyze: validated structured analysis.
- POST /incidents/{id}/tests: approved invariant ID.
- POST /tests/{id}/runs: allowlisted buggy/fixed enum; 202 job ID.
- GET /runs/{id}; GET /incidents/{id}/verification; GET /tests/{id}/export.
- POST /demo/trigger: synthetic fixture only, bounded quota.
Return 401/403 for auth, 404 unknown, 422 invalid schema, 429 rate limits. Public demo uses isolated synthetic sessions and limited jobs; local developer config uses authenticated key.

## 8. Incident-to-Test and replay design
Inputs: ordered evidence, approved adapter, sanitized fixture, deterministic failure injection, expected invariant and code version. Validate all required fields; reject incomplete state and unsupported adapters. AI may propose a supported invariant; developer approves it. Deterministic generator renders a reviewed pytest template and fixture, never arbitrary LLM-generated executable code. Hash both artifacts. Runner selects only bundled buggy/fixed versions, resets isolated database, injects same failure, runs exact test, collects logs and destroys fixture. Verify only if failure is invariant-specific and artifact hashes match; an unexpected exception or timeout is inconclusive.

Illustrative test (helper functions implemented by bundled adapter):
```python
def test_failed_checkout_keeps_balance(client, seed_user, fail_order_insert):
    user = seed_user(balance=500_000)
    fail_order_insert.enable()
    response = client.post('/checkout', json={'user_id': user.id, 'amount': 150_000})
    assert response.status_code == 500
    assert read_balance(user.id) == 500_000
    assert count_orders(user.id) == 0
```
The fix uses one atomic database transaction for debit and order creation, with rollback on failure. Synthetic payment only. Real external payment side effects require separate idempotency and compensation design.

## 9. Security and reliability
Threats: credential leakage, prompt injection in captured events, arbitrary execution, cross-project access, replay side effects, public abuse and telemetry backpressure. Controls: allowlist source fields, recursively redact secrets and revalidate on server; no raw request bodies by default; sanitize exceptions/logs; only synthetic demo data; treat captured text as untrusted data, not instructions; validate AI JSON; no AI command execution or auto-patching; hash project keys; enforce ownership, quotas, payload limits and retention. Runner is separate, non-root, network-disabled, resource-limited, read-only code and disposable writable scratch, with no production credentials. No host Docker socket exposed to public API. If hosted isolation cannot be verified, disable public replay execution; demonstrate real replay locally/video and provide clearly labeled recorded evidence in hosted UI. Do not pretend prerecorded results are live.

## 10. Test plan and release gates
- Unit: nested redaction; trace context/sequence; schema validation; idempotency; incident state machine; generator output hashes; AI evidence validation.
- Property tests: arbitrary nested forbidden keys are removed; duplicate events cannot duplicate storage; input arrival permutation gives same timeline order; VERIFIED impossible without matching test/fixture and correct buggy/fixed outcomes.
- Integration: SDK to collector to DB to UI; unauthorized and malformed events rejected; collector outage does not break checkout; job quota, timeout and reset.
- E2E: trigger checkout, inspect evidence, generate test, run buggy/fixed, compare, export. Five repeated successful workflows.
- Security: no seeded secrets captured; runner cannot reach external network or read production credentials; no arbitrary command/path accepted; no cross-session data leaks.
- Release: P0 acceptance criteria pass, clean clone runs per README, real metrics recorded, no high-severity safety defect, public repo and demo video accessible.

## 11. Implementation plan (WIB)
Assumption: one developer, approximately 35–50 focused engineering hours. Hard deadline 5 Dec 05:00 WIB; submit by 4 Dec 20:00 WIB if possible. Dependency chain: demo -> SDK/store -> timeline -> generator -> replay -> verification -> release.
| Date | Tasks | Exit criteria |
|---|---|---|
| 27 Nov | New repo, Kiro specs/steering, Compose, buggy/fixed checkout and baseline test | Deterministic fail and pass locally |
| 28 Nov | SDK, state hooks, redaction, authenticated ingestion, DB migrations | Correlated sanitized events persisted |
| 29 Nov | Incident detection, timeline, inspector, state diff | Live synthetic incident visible |
| 30 Nov | AI adapter/fallback, evidence validation, invariant selector, template generator/export | Incident yields valid test artifact |
| 1 Dec | Isolated replay worker, bounded jobs, version selection, before/after results | Expected failure then pass with identical artifacts |
| 2 Dec | E2E, Hypothesis, privacy/isolation checks, UI edge states | Five repeat runs, security gates pass |
| 3 Dec | Safe deploy, UI polish, README, Kiro evidence, screenshots | Fresh local setup and accessible demo |
| 4 Dec | Final QA, video, Devpost submission | Public repo, license, .kiro, video and instructions verified |

Cut order: dependency graph, second scenario, OpenTelemetry, advanced AI prompts, hosted execution (retain safe local replay). Never cut verified fail/pass proof, redaction or isolation. Freeze new features on 2 Dec.

## 12. Kiro workflow and repository
Specs: capture-and-ingestion, incident-explorer, incident-to-test, replay-and-verification, security-and-release. Each spec includes requirements.md (testable EARS-style criteria), design.md (contracts, diagrams and correctness properties), tasks.md (small implementation steps and dependencies). Steering: product, tech, structure, security and testing. Hooks: targeted lint and tests on relevant edits/task completion. Use correctness/property tests for core invariants. Optional MCP/agents only if needed. Track actual Kiro usage, decision, artifact path and observed outcome in docs/kiro-usage.md. Commit .kiro artifacts; never commit credentials.

First Kiro prompt:
> Read docs/PRD.md. Create a requirements-first spec for the checkout demo and capture/ingestion. Use deterministic failure fixtures, explicit state hooks, redaction and authenticated batch ingestion. Do not implement AI/UI until baseline buggy/fixed tests and ingestion integration pass. Produce requirements, design, task dependencies and correctness properties. Ask for approval before executing tasks. Keep P1/P2 out of scope.

Repository layout:
```
blackbox/
  .kiro/specs/
  .kiro/steering/
  .kiro/hooks/
  apps/dashboard/
  services/api/
  services/replay/
  packages/blackbox-sdk/
  examples/checkout-demo/
  tests/
  docs/PRD.md
  docs/kiro-usage.md
  .github/workflows/ci.yml
  docker-compose.yml
  .env.example
  README.md
  LICENSE
```
Choose MIT if compatible with all dependencies/contributions. Ignore .env, real captured data, database dumps and private keys, not .kiro.

## 13. Demo, business and submission
Three-minute demo: 0:00–0:25 problem/pitch; 0:25–0:55 trigger synthetic checkout and show lost balance; 0:55–1:25 inspect timeline and evidence; 1:25–2:05 generate test and run buggy version; 2:05–2:35 run fixed version and compare; 2:35–3:00 show Kiro specs, correctness tests, architecture and impact. Distinguish real runs from recordings. Provide seeded incident and reviewer instructions.

Judging positioning: impact = reduced manual debugging/test preparation (measure against same-scenario baseline); implementation = integrated SDK, state capture, analysis and isolated runner; design = evidence-first UX; innovation = invariant-specific test and replay proof; presentation = coherent end-to-end demo. Business hypothesis: open-source SDK and local runner, paid hosted retention, collaboration and CI integration later. Validate willingness to pay; no invented revenue or performance claims.

Submission: new project during official period; develop using Kiro and document actual use; public GitHub and open-source license; commit .kiro; working project and testing instructions; accessible demo video; description and Frankenstein category; student prize information if eligible. Optional blog only after P0. Verify exact official requirements before submitting. Deadline 4 Dec 2026 22:00 UTC = 5 Dec 2026 05:00 WIB.

## 14. Risks, assumptions and open decisions
| Risk | Mitigation |
|---|---|
| Universal replay infeasible | One adapter, explicit fixture and deterministic failure; reject unsupported cases |
| AI hallucination/no API key | Evidence validation, source labels, rules fallback |
| Unsafe remote execution | Trusted templates only; disable hosted execution unless isolation tested |
| Missing SDK evidence | Explicit hooks, completeness flags, document dropped events |
| Tight deadline | Daily exit gates, P0 freeze, cut P1 early |
| Competitive overlap | Demonstrate identical test/fixture hashes and invariant-specific before/after evidence |

Open decisions: actual team size, hosting, model provider/key, repository name, student eligibility and final video setup. This is a proposed plan, not implemented or tested software. No claim of full production readiness.

## References
- Official event: https://kiroween.devpost.com/
- Rules: https://kiroween.devpost.com/rules
- Kiro Specs: https://kiro.dev/docs/specs/
- Steering: https://kiro.dev/docs/steering/
- Correctness: https://kiro.dev/docs/specs/correctness/
- First project: https://kiro.dev/docs/getting-started/first-project/
- Existing competitive capabilities: https://sentry.io/resources/automated-debugging/ and https://blog.sentry.io/agents-need-production-context/
