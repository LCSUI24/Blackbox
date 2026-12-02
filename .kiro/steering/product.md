---
inclusion: always
---

# BlackBox — Product Steering

## Vision
BlackBox is a state-aware incident reconstruction and verification platform.
Core promise: turn a recorded failure into a reproducible test, then verify a
developer-approved fix with before/after proof.

Tagline: **Rewind. Reproduce. Repair.**
Hackathon: Kiroween 2026 — Frankenstein category.
Hard deadline: 4 Dec 2026 20:00 WIB (submit); 5 Dec 2026 05:00 WIB (close).

## Problem
A stack trace alone does not reveal incorrect business state. Developers
manually gather evidence, reconstruct preconditions, reproduce bugs, and
confirm fixes. BlackBox automates that chain.

## Target users
- **Primary:** backend developers and small engineering teams using FastAPI.
- **Secondary:** QA engineers and incident reviewers.

## Positioning
Invariant-driven incident-to-test with reproducibility evidence and paired
before/after runs. Sentry Seer and similar tools already analyze errors and
propose fixes — do not claim universal replay or market uniqueness.

## MVP scope (P0 — must ship)
| # | Capability |
|---|---|
| 1 | Python SDK: FastAPI middleware + explicit `record_event`/`capture_state` hooks |
| 2 | Authenticated HTTPS batch ingestion with redaction and deduplication |
| 3 | Incident timeline and state inspector |
| 4 | AI hypothesis (evidence IDs, confidence) with labeled rule-based fallback |
| 5 | Template-based pytest + fixture generator (checkout adapter only) |
| 6 | Isolated replay worker: buggy and fixed versions |
| 7 | Before/after VERIFIED verdict |
| 8 | Safe synthetic demo trigger (`POST /demo/trigger`) |
| 9 | Documentation, README, and passing test suite |

## P1 — deferred (do not start until P0 gates pass and feature freeze lifted)
Dependency graph, downloadable reproduction bundle, second scenario, frontend
events, optional OpenTelemetry bridge.

## P2 — out of scope for hackathon
More frameworks, generic fixture adapters, multi-tenant workspaces,
GitHub/CI integration, patch proposals.

## Explicitly excluded
Arbitrary production database restoration, unrestricted LLM-generated
executable code, automatic production repair, real payments, arbitrary
uploaded repositories, universal deterministic replay.

## Success targets (measure and report deviations)
- 5/5 repeat runs reproduce the invariant failure on buggy code, pass on fixed.
- Zero seeded secrets in captured events or model input.
- Stable timeline ordering and duplicate-free storage.
- Replay completes in < 30 s on documented hardware.
- Dashboard seeded incident loads in < 2 s p95.
- Fresh local setup completes in < 10 min (excluding image downloads).

## Flagship scenario (the demo)
Synthetic user with Rp 500,000 checks out for Rp 150,000. Buggy version
debits before a deterministic order-insert failure. HTTP 500 returned,
balance Rp 350,000, no order created. BlackBox records the incident, generates
the invariant test, runs it against buggy code (FAIL) and fixed code (PASS),
and shows side-by-side proof with artifact hashes.

## Feature freeze
No new P0 features after 2 Dec 2026. Cut P1 early if any P0 gate is at risk.
Never cut: verified fail/pass proof, redaction, or sandbox isolation.

## Delivery approach
Build one working vertical slice first: buggy checkout → SDK → ingestion →
incident row. Then add the timeline, generator and replay on top of it.
Simplicity follows `ponytail.md`, but never at the cost of correctness,
redaction or isolation.

## Risk register (PRD-identified)
- **R1 — Replay isolation:** the network-connected orchestrator and the
  network-disabled sandbox are separate containers. Neither gets the Docker
  socket; the sandbox gets no credentials. If hosted isolation cannot be
  verified, public execution is disabled and recorded evidence is labeled.
- **R2 — Fixture DB isolation:** the demo SQLite never shares a connection,
  volume or credentials with the platform PostgreSQL.
- **R3 — LLM cost:** hard limit of 50 AI calls per project per day.
- **R4 — Trace integrity:** order is `sequence ASC, received_at ASC`; gaps,
  duplicates, late arrivals and missing parents mark a trace incomplete.
- **R5 — Cross-project poisoning:** ownership comes only from the
  authenticated key, enforced by composite keys and app checks; a
  client-supplied `project_id` is rejected.
- **R6 — Generator scope creep:** FR-07 is checkout-adapter-only in P0;
  generic adapters are P2.
- **R7 — Silent incident miss:** the buggy checkout returns a handled
  HTTP 500, so incidents are triggered by handled 5xx, unhandled
  exceptions and explicit invariant violations, not by exceptions alone.