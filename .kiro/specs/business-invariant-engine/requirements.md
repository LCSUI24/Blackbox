# Requirements Document

## Introduction

This spec turns BlackBox's checkout-only investigation into a reusable business-state check. A developer declares named invariants over captured before/after state and operation inputs. BlackBox then shows that a request can return HTTP 200 and still break a business rule. The flagship addition is a "silent double charge" checkout scenario. It runs end to end through real app transactions, the SDK, the collector and PostgreSQL. It is reproduced and verified with the existing template, sandbox and verdict engine.

**Already in place, reused rather than rebuilt:**
- SDK: `capture_state` (`{"pre","post"}` payload filtered by per-operation safe-field schemas), `report_invariant_violation` (domain event `invariant_violation` carrying `invariant_id`), shared `blackbox.redaction`, `ConfigurationError` at `init`.
- API: the incident trigger `invariant_violation` in `incidents.py` already opens one incident per trace whatever the HTTP status, stores `incidents.invariant_id` and deduplicates on `(project_id, trace_id)` and `(project_id, event_id)`.
- `checkout_v1.py`: Template, Fixture validation, Job_Spec parsing, `classify`, `verdict`, hashes and Code_Fingerprints (`code_sha256`). `test_artifacts` already stores `adapter` and `invariant_id`.
- `analysis.py`: `rule_fallback` and `derive_fixture`. `investigation.py`: analysis, generate, verify and investigation endpoints. `replay.py`: sandbox runner.
- Dashboard (Visual Redesign V2): DemoPanel scenarios `success`/`failure`, `StateCorruption` with `detectCorruption` in `lib/diff.ts`, InvestigationPanel, VerificationPanel.

**Assumptions:**
- Invariants are evaluated in the SDK, in-process, when `capture_state` runs. The API only stores and acts on the recorded results, so no rule is ever sent to or run by the server.
- The demo registers only `checkout_debits_once`. Its precondition (exactly one new order) is false in the existing failure scenario. That scenario therefore records no Invariant_Result, keeps its `http_5xx` trigger and keeps the `failed_checkout_keeps_balance` path unchanged.
- The double charge is injected deterministically per request, the same way `fail_order_insert` is today. The injection simulates a lost commit acknowledgement that makes checkout retry. Buggy retries the debit without idempotency; fixed does not debit twice.

**Out of scope:** server-side rule storage or editing, a rule UI, adapters beyond checkout, arbitrary repositories or code, automatic patches, dashboard redesign, P1/P2 items. This spec does not claim universal test generation or replay.

## Glossary

- **SDK**: `packages/blackbox-sdk` (`blackbox`).
- **API**: `services/api`. **Collector**: its `POST /api/v1/events/batch`.
- **Demo_App**: `examples/checkout-demo` with variants `buggy` and `fixed`.
- **Sandbox**: The existing replay runner (`examples/checkout-demo/replay.py`, Compose `replay-sandbox`).
- **Dashboard**: `apps/dashboard`, the Visual Redesign V2 UI.
- **Invariant_Rule**: Data that the developer passes to `blackbox.init`. It has `id` (matching `[a-z0-9_]{1,128}`), `operation`, an optional list of `when` Comparisons (all must hold) and one `expect` Comparison.
- **Comparison**: `{op, left, right}` with `op` one of `==`, `!=`, `<`, `<=`, `>`, `>=`, and `left` and `right` being Expressions.
- **Expression**: a Safe_Integer literal; a Field_Ref; or `{"add"|"sub": [Expression, Expression]}`, nested at most 4 levels.
- **Safe_Integer**: An `int` (not `bool`) with absolute value at most 2^53−1.
- **Rule_Limits**: At most 32 Invariant_Rules per `init` and at most 8 `when` Comparisons per rule.
- **Field_Ref**: A string `pre.<field>`, `post.<field>` or `input.<field>`, naming a field declared as `int` in the operation's state schema (`safe_fields[operation]`) or input schema (`safe_fields["<operation>.input"]`).
- **Operation_Input**: The inputs of one operation (for checkout: `amount`), filtered by the input schema `safe_fields["<operation>.input"]` and recorded with the State_Snapshot.
- **State_Snapshot**: The `state_snapshot` event written by `capture_state`.
- **Invariant_Result**: One of `PASS`, `VIOLATED` or `INSUFFICIENT_EVIDENCE`, recorded as one Result_Event.
- **Result_Event**: A `domain_event` whose `parent_event_id` is the State_Snapshot. Its payload has `invariant_id`, `result`, `expected` (the evaluated `right`), `actual` (the evaluated `left`) and `missing` (unresolved Field_Refs). Its operation is `invariant_violation` for `VIOLATED`, and `invariant_check` otherwise.
- **Confirmed_Violation**: An `invariant_violation` domain event whose payload has `result` `VIOLATED`, a valid `invariant_id`, Safe_Integer `expected` and `actual`, and an empty `missing` list.
- **Legacy_Violation**: An `invariant_violation` domain event whose payload has no `result` key, as written by the existing `report_invariant_violation`.
- **Debit_Invariant**: `checkout_debits_once`. When `post.order_count == pre.order_count + 1`, it expects `post.balance == pre.balance - input.amount`.
- **Failed_Checkout_Invariant**: The existing `failed_checkout_keeps_balance`.
- **Supported_Invariant**: Debit_Invariant or Failed_Checkout_Invariant, the only invariants with a bundled Template.
- **Debit_Template**: A new reviewed pytest template for the Debit_Invariant. It has the same three Fixture integer slots as the existing Template.
- **Debit_Assertion**: The Debit_Template line asserting `balance == INITIAL_BALANCE - AMOUNT`.
- **Double_Charge_Injection**: The deterministic per-request toggle that triggers the checkout retry path.
- **Playground**: `/demo` (`components/DemoPanel.tsx`) with Demo_App `POST /demo/trigger`.

## Requirements

### Requirement 1: Declarative Invariant Rules

**User Story:** As a backend developer, I want to declare named business invariants as typed data, so that I can check business state without writing executable rule code.

#### Acceptance Criteria

1. WHERE `blackbox.init` receives an `invariants` list, THE SDK SHALL validate every Invariant_Rule against the Glossary grammar and store the valid rules per `operation`.
2. IF an Invariant_Rule has an unknown key, an unknown `op`, a literal that is not a Safe_Integer (including `bool`), a malformed Field_Ref, nesting deeper than 4, a duplicate `id`, an `operation` not declared in `safe_fields`, or the rules exceed the Rule_Limits, THEN THE SDK SHALL raise `ConfigurationError` from `init`, naming the rule `id` and field path without echoing values.
3. THE SDK SHALL evaluate Invariant_Rules only by interpreting the allowlisted Comparisons and the `add`/`sub` Expressions. The SDK SHALL use no `eval`, `exec`, `compile`, imports or attribute access driven by rule data.
4. WHERE `capture_state` receives `inputs`, THE SDK SHALL record the Operation_Input in the State_Snapshot payload as `input`, filtered by the input schema `safe_fields["<operation>.input"]` and then redacted.
5. WHILE no Invariant_Rule is registered for an operation, THE SDK SHALL emit exactly the events that the operation emits today.

### Requirement 2: Invariant Evaluation and Results

**User Story:** As an incident reviewer, I want every invariant check recorded with expected and actual values, so that a violation is evidence and not a guess.

#### Acceptance Criteria

1. WHEN `capture_state` records a State_Snapshot for an operation with registered Invariant_Rules, THE SDK SHALL evaluate each rule against that snapshot's `pre`, `post` and `input`, and enqueue one Result_Event per rule whose `when` Comparisons all hold.
2. IF any Field_Ref of a rule's `when` or `expect` is absent or not a Safe_Integer in the filtered snapshot, THEN THE SDK SHALL record `INSUFFICIENT_EVIDENCE` with the unresolved Field_Refs in `missing`, and `null` for each value that cannot be computed.
3. WHEN every Field_Ref resolves, THE SDK SHALL record `PASS` if the `expect` Comparison holds and `VIOLATED` otherwise, with integer `expected` and `actual`.
4. IF a `when` Comparison resolves to false, THEN THE SDK SHALL record no Result_Event for that rule.
5. IF rule evaluation raises any error, THEN THE SDK SHALL count a drop, record no `VIOLATED` result for that rule, and leave the response and any original exception unchanged.
6. FOR ALL snapshots, THE SDK SHALL produce identical Invariant_Results for identical `pre`, `post` and `input` (deterministic evaluation).
7. IF an evaluated `add` or `sub` result is not a Safe_Integer, THEN THE SDK SHALL record `INSUFFICIENT_EVIDENCE` with `null` for that value and SHALL record no `VIOLATED` result for that rule.

### Requirement 3: Incidents From Confirmed Violations

**User Story:** As a developer, I want a confirmed violation to open an incident even when the request succeeded, so that silent business failures are not missed.

#### Acceptance Criteria

1. WHEN the Collector ingests a Confirmed_Violation, THE API SHALL open one incident for its trace with trigger `invariant_violation` and that `invariant_id`, through the existing trigger path and whatever the request's HTTP status.
2. WHEN the Collector ingests a Result_Event with `result` `PASS` or `INSUFFICIENT_EVIDENCE`, THE API SHALL store the Result_Event and open no incident from that event.
3. WHEN a Result_Event is re-posted, or a second trigger arrives for the same trace, THE API SHALL keep exactly one incident for that trace and one stored row per `(project_id, event_id)`.
4. THE API SHALL apply the existing redaction, schema validation, limits and project ownership to Result_Events unchanged.
5. IF an `invariant_violation` event has a `result` key but is not a Confirmed_Violation, THEN THE API SHALL store the event and open no incident from that event.
6. WHEN the Collector ingests a Legacy_Violation, THE API SHALL open an incident exactly as it does today.

### Requirement 4: Silent Double Charge Scenario

**User Story:** As a hackathon judge, I want a checkout that returns HTTP 200 but charges twice, so that I see a business failure that a status-code monitor misses.

#### Acceptance Criteria

1. WHEN the Playground triggers scenario `double_charge` on variant `buggy`, THE Demo_App SHALL start from balance 500000, purchase 150000 through the real `/checkout` route with Double_Charge_Injection enabled, and return HTTP 200 with one new order and balance 200000.
2. WHEN the Playground triggers scenario `double_charge` on variant `fixed`, THE Demo_App SHALL return HTTP 200 with one new order and balance 350000.
3. THE Demo_App SHALL register the Debit_Invariant and pass `amount` as Operation_Input to `capture_state("checkout", ...)`, so that the buggy run records a `VIOLATED` Result_Event (expected 350000, actual 200000) and the fixed run records `PASS`.
4. THE Demo_App SHALL deliver the scenario's events through the SDK, the Collector and PostgreSQL. The Dashboard SHALL show only the values from the trigger response and the stored records.
5. THE Demo_App SHALL keep scenarios `success` and `failure` with their current HTTP statuses, balances, order counts and incident triggers.

### Requirement 5: Test Generation for Supported Invariants

**User Story:** As a developer, I want a deterministic regression test for the violated invariant, so that I can reproduce the double charge from recorded inputs.

#### Acceptance Criteria

1. WHEN `POST /api/v1/incidents/{id}/tests` receives `{"invariant_id": "checkout_debits_once", "approved": true}`, THE API SHALL derive the Fixture as `initial_balance = pre.balance`, `amount = input.amount`, `initial_orders = pre.order_count`, render the Debit_Template, store one Artifact with `invariant_id` `checkout_debits_once`, and return HTTP 201.
2. IF the trace is not `complete`; there is not exactly one `VIOLATED` Debit_Invariant Result_Event; its `parent_event_id` does not name a `checkout` State_Snapshot in the same trace; `pre.balance`, `pre.order_count`, `post.balance`, `post.order_count` or `input.amount` is not an integer; `post.order_count` is not `pre.order_count + 1`; the Result_Event's `expected` is not `pre.balance - input.amount` or its `actual` is not `post.balance`; the Request_End `route` is not `/checkout` or its status is not 200; or a Fixture value is outside the existing `validate_fixture` limits, THEN THE API SHALL return HTTP 422 `insufficient_evidence` and store no Artifact.
3. THE API SHALL take `amount` only from the recorded `input.amount` and never from the difference between `pre.balance` and `post.balance`.
4. THE API SHALL render the Failed_Checkout_Invariant Template byte-identically to its current output, so that existing Artifact hashes stay valid.
5. IF `invariant_id` is not the incident's `supported_invariant` (7.5), THEN THE API SHALL return HTTP 422 `unsupported_invariant` and store no Artifact, and the incident SHALL stay readable and analyzable.
6. WHEN `POST /api/v1/incidents/{id}/analysis` falls back to rules for an incident with a Confirmed_Violation, THE Rule_Fallback SHALL resolve the State_Snapshot through the Result_Event's `parent_event_id` for any operation, and SHALL report a Hypothesis that names the invariant, `expected` and `actual`, and cites the Result_Event and State_Snapshot ids.

### Requirement 6: Replay and Verification for Both Invariants

**User Story:** As a security engineer, I want both supported invariants verified by the existing sandbox and verdict rules, so that VERIFIED keeps its strict meaning.

#### Acceptance Criteria

1. THE Sandbox SHALL accept a Job_Spec whose `invariant` is a Supported_Invariant, re-render the matching bundled template from the Fixture integers, and keep the existing `invalid_job` and `hash_mismatch` handling.
2. THE API SHALL classify a Debit_Invariant run as `FAIL_EXPECTED` only when the existing `classify` conditions hold with the Debit_Assertion as the failing line, and as `PASS` under the existing `PASS` conditions; any other result SHALL be `INCONCLUSIVE`.
3. THE API SHALL set the Verdict to `VERIFIED` only when both Run_Results report the Artifact's `test_hash` and `fixture_hash`, each reported variant equals the requested variant, buggy is `FAIL_EXPECTED` on the invariant's expected assertion line, fixed is `PASS`, and both Run_Results report identical `code_sha256`.
4. WHEN a Debit_Invariant Artifact is verified, THE same test and Fixture SHALL fail on `buggy` at the Debit_Assertion and pass on `fixed`.
5. THE Sandbox SHALL keep its network, credential, filesystem, resource and 30 s timeout restrictions, and SHALL run only bundled templates and bundled `buggy`/`fixed` code.

### Requirement 7: Investigation and Dashboard Evidence

**User Story:** As an incident reviewer, I want the incident page to show the invariant evidence for an HTTP 200 violation, so that I can analyze, generate and verify without guessing.

#### Acceptance Criteria

1. THE Playground SHALL offer scenario `double_charge` beside `success` and `failure`. For `double_charge`, it SHALL wait for an incident on `buggy` and for a complete trace on `fixed`.
2. WHEN a trace has Result_Events, THE Dashboard SHALL show each one's invariant id, result, expected value, actual value, their difference and a link to its State_Snapshot step, in place of the `detectCorruption` callout.
3. WHEN an incident's trigger is `invariant_violation` and its request returned a status below 500, THE Dashboard SHALL show the HTTP status together with the label "Business invariant violated".
4. IF a Result_Event is `INSUFFICIENT_EVIDENCE`, THEN THE Dashboard SHALL label it "Insufficient evidence" and SHALL show no violation or corruption callout for it.
5. THE `GET /api/v1/incidents/{id}/investigation` response SHALL include `supported_invariant`, set to the Supported_Invariant that the generator accepts for the incident or `null`. THE Investigation_Panel SHALL use that value in the generate request and show the text "Replay not supported for this invariant" when it is `null`.
6. THE Dashboard SHALL keep the Visual Redesign V2 layout, components, key handling and text-only rendering, and SHALL add only the controls and evidence of 7.1 to 7.5 and 7.7 to 7.9.
7. WHEN a Playground result has HTTP status below 500, at least one order created, and `balance_before - balance_after` greater than the scenario price, THE Playground SHALL show the HTTP status, that an order was created, the charged amount and the amount above the price, all computed from the trigger response.
8. THE Dashboard SHALL show the failed-checkout "State corruption" callout only when the trace is `complete`, the step's State_Snapshot is a `checkout` snapshot with integer `pre`/`post` `balance` and `order_count`, the trace's Request_End status is at least 500, `order_count` is unchanged and the balance fell; otherwise THE Dashboard SHALL show the recorded state without a corruption callout.
9. THE Verification_Panel SHALL compute the expected balance from the Artifact whose id matches the verification, as `fixture.initial_balance` for `failed_checkout_keeps_balance` and `fixture.initial_balance - fixture.amount` for `checkout_debits_once`, and SHALL show the buggy actual balance only when it is parsed from the buggy run's failing assertion line and that line's expected value equals the computed expected balance.

### Requirement 8: Activity Window Upper Bound

**User Story:** As a developer, I want the overview activity to exclude records stamped after now, so that charts never show the future.

#### Acceptance Criteria

1. WHEN `GET /api/v1/overview/activity` is called, THE API SHALL count only traces, incidents, latency events and verifications whose timestamp is at most the clock's current time and at least the Range start.
2. THE API SHALL keep the existing Bucket list, Range sizes and response shape.

### Requirement 9: Tests, Security and Documentation

**User Story:** As the maintainer, I want the invariant engine proven and its limits documented, so that the reusable parts and the adapter-bound parts are clear.

#### Acceptance Criteria

1. THE test suite SHALL include SDK tests for a non-checkout invariant (inventory `post.stock >= 0`) that cover `PASS`, `VIOLATED` and `INSUFFICIENT_EVIDENCE`, plus `ConfigurationError` for each case of 1.2.
2. THE test suite SHALL include integration tests on real PostgreSQL for an HTTP 200 `VIOLATED` incident, a valid success with `PASS` and no incident, an `INSUFFICIENT_EVIDENCE` result with no incident, a malformed structured `invariant_violation` with no incident, a Legacy_Violation that still opens an incident, and cross-project isolation of Result_Events and invariant incidents.
3. THE test suite SHALL include replay tests, run as host subprocesses, showing that each Supported_Invariant's Artifact gives `FAIL_EXPECTED` on `buggy` and `PASS` on `fixed`, on each of 5 repeats.
4. THE test suite SHALL include an activity test showing that a record stamped after the clock's now is excluded and a record stamped at now is counted.
5. WHEN this spec is complete, THE existing test suites SHALL pass, and seeded secrets placed in `pre`, `post` and `inputs` SHALL appear in no stored event or response.
6. THE README SHALL list as reusable: Invariant_Rule declaration, evaluation, Result_Events, incident creation and dashboard evidence. It SHALL list as adapter-bound: Fixture derivation, templates, replay and verification, which support only the two checkout Supported_Invariants.

## Correctness Properties

Hypothesis profile: `max_examples=200` in CI, 50 locally.

### CP-1: Missing Evidence Is Never a Violation (prop_missing_never_violated)

For any rule and any snapshot where a referenced field is absent, not a Safe_Integer, or an `add`/`sub` result is not a Safe_Integer, the result is `INSUFFICIENT_EVIDENCE` or no result, never `VIOLATED`.

- Covers: 2.2, 2.5, 2.7, 7.4.

### CP-2: Evaluation Matches a Reference Model (prop_eval_model)

For any valid rule and any all-integer snapshot, the result equals a direct Python evaluation of the same Comparison over the same integers.

- Covers: 2.3, 2.6.

### CP-3: Rule Grammar Is Closed (prop_rule_validation)

For any JSON-like value given as a rule, `init` either accepts a rule within the grammar or raises `ConfigurationError`. Evaluation of an accepted rule never raises into the caller.

- Covers: 1.2, 1.3, 2.5.

### CP-4: One Incident per Violated Trace (prop_violation_single_incident)

For any arrival order and repetition of a trace's events, including Confirmed_Violations or Legacy_Violations, exactly one incident exists for that trace. No incident exists when the trace has only `PASS`, `INSUFFICIENT_EVIDENCE` or malformed structured results and no other trigger.

- Covers: 3.1, 3.2, 3.3, 3.5, 3.6.

### CP-5: Amount From Inputs (prop_amount_from_input)

For any snapshot with `input.amount = a` and any `post.balance`, the derived Debit_Invariant Fixture has `amount = a`, or generation returns 422; contradictory or incomplete evidence of 5.2 always returns 422.

- Covers: 5.1, 5.2, 5.3.

### CP-6: VERIFIED Gate With Fingerprints (prop_verified_requires_match)

For all Outcome, variant, failing line, hash and Code_Fingerprint combinations, the Verdict is `VERIFIED` iff buggy = `FAIL_EXPECTED` on the invariant's expected assertion line, fixed = `PASS`, the reported variants match, both hashes match the Artifact and both runs report identical Code_Fingerprints.

- Covers: 6.2, 6.3.

### CP-7: Activity Excludes the Future (prop_activity_no_future)

For any set of records stamped relative to now, the Activity counts include exactly those stamped within `[Range start, now]`.

- Covers: 8.1.
