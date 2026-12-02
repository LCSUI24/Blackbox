---
inclusion: always
---

# BlackBox — Testing Steering

## Philosophy
Correctness first: test that invariants hold, not only that functions
return. Hypothesis covers core data invariants, example tests cover the
rest, integration tests cover the SDK → API → DB chain, and E2E covers the
demo journey. Tests are written in the same task as the code they cover,
before that phase's checkpoint.

## Test layers

| Layer | Tool | Location | Runs on |
|---|---|---|---|
| Unit | pytest | `tests/unit/` | every push |
| Property | pytest + Hypothesis | `tests/property/` | every push |
| Integration | pytest + real PostgreSQL | `tests/integration/` | every push (CI service container) |
| Security | pytest | `tests/security/` | every push + pre-release |
| E2E | pytest (+ Playwright smoke once the dashboard exists) | `tests/e2e/` | pre-release |

## Deterministic fixtures
- Synthetic data only. Fixed user UUID
  `00000000-0000-0000-0000-000000000001`, balance `500_000`, checkout
  `150_000`.
- Expected state after a failed checkout: buggy `350_000` and 0 orders;
  fixed `500_000` and 0 orders. Both return HTTP 500.
- No unseeded `uuid4()`, `datetime.now()` or randomness in test code;
  inject clocks and ID factories.
- Secrets used in tests are obviously fake, e.g. `SEEDED-SECRET-<n>`, and
  are planted only to prove they never come back out.

## Two kinds of checkout tests (do not merge them)
1. **Characterization tests** pin each version's actual behavior:
   `test_buggy_characterization` (500, `350_000`, 0 orders) and
   `test_fixed_characterization` (500, `500_000`, 0 orders). Both pass.
2. **Regression test** is one identical test,
   `test_failed_checkout_keeps_balance` (500, `500_000`, 0 orders), run
   against both versions. It must fail on buggy with an `AssertionError` on
   the balance assertion and pass on fixed. This is the shape the
   generator reproduces later.

## Replay outcome classification (replay-and-verification spec)
- `FAIL_EXPECTED`: the run fails only on the approved invariant assertion.
- `PASS`: exit code 0.
- `INCONCLUSIVE`: timeout, crash, a different exception, a different
  failed assertion, a collection error, or an artifact hash mismatch.
- `VERIFIED` requires buggy=`FAIL_EXPECTED`, fixed=`PASS`, and identical
  test and fixture hashes on both runs. Anything else is not VERIFIED.

## Required P0 tests by spec

capture-and-ingestion:
- characterization and regression tests above, 5 repeats each
- handled HTTP 500 opens an incident; unhandled exception opens one;
  explicit invariant violation opens one; HTTP 200 does not
- route template recorded, not the resolved path
- SDK non-interference: hooks, queue, sender and middleware failures leave
  status, headers, body and the original exception unchanged
- nested secret redaction (SDK and API), safe-field schema enforcement
- sequence gaps, duplicate sequences, out-of-order arrival, late parent
- cross-project isolation (DB constraint and app check)
- auth 401, schema 422, size 413, rate limit 429, retention delete
- seeded-secret leakage across payloads, errors and logs

incident-to-test: generator hash stability, unsupported schema 422,
evidence-ID validation, rule fallback labeling.

replay-and-verification: outcome classification, VERIFIED gate, sandbox
network denial, no credentials in sandbox.

## Property tests (Hypothesis)

| Property | Statement |
|---|---|
| `prop_redaction_complete` | After redaction, no forbidden key remains at any depth of any nested dict/list |
| `prop_redaction_preserves_safe` | Redaction never removes or changes a key that is not forbidden |
| `prop_no_duplicate_storage` | Re-submitting events any number of times stores each `(project_id, event_id)` once |
| `prop_timeline_order_independent` | Any arrival order of the same events yields the same timeline and completeness |
| `prop_completeness_exact` | A trace is complete iff start at 1, an end, contiguous sequences, no duplicates, no missing parents |
| `prop_sequence_monotonic` | Within one request, sequences are exactly `1..N` |
| `prop_project_isolation` | No interleaving of two projects' batches lets one project's rows reference or alter the other's |
| `prop_verified_requires_match` | VERIFIED only with buggy=FAIL_EXPECTED, fixed=PASS, matching hashes (replay spec) |

## CI
- `ruff check`, `ruff format --check`, `mypy --strict` (SDK and API).
- Unit, property, security and integration tests; PostgreSQL 16 service
  container.
- Hypothesis: `max_examples=200` in CI (`HYPOTHESIS_PROFILE=ci`), 50
  locally.

## Test data rules
- No real user data or real keys; the test project key is
  `bbk_test_0000000000000000000000000000000000000000000`.
- Coverage is reported; no hard floor in P0.

## Correctness properties (never regress)
1. SDK failure never changes the original response or exception.
2. A re-posted event never creates a second row.
3. No forbidden key survives redaction at any depth, in SDK or API.
4. Timeline and completeness do not depend on arrival order.
5. No row of one project can reference or change another project's rows.
6. Handled 5xx, unhandled exceptions and invariant violations each open
   exactly one incident per trace.
7. VERIFIED is impossible without matching hashes and correct outcomes.
8. The generator is byte-identical for identical input.