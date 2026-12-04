# Design Document: Business Invariant Engine

## Overview

The engine adds one small interpreter to the SDK and reuses everything downstream. A developer passes invariant rules as data to `blackbox.init`. When `capture_state` records a snapshot, the SDK evaluates the rules registered for that operation and enqueues one Result_Event per rule whose precondition holds. A `VIOLATED` result uses the existing operation `invariant_violation`, so the existing incident trigger opens the incident with no API change. `PASS` and `INSUFFICIENT_EVIDENCE` use a new operation `invariant_check`, which the API stores like any other domain event and which triggers nothing.

The checkout adapter gains a second reviewed template (`checkout_debits_once`), a second fixture derivation that reads `input.amount`, and an invariant-keyed expected assertion line. The demo gains a deterministic "lost commit acknowledgement" injection that makes the buggy variant debit twice while returning HTTP 200.

Research: no external research was needed. Every decision below follows from the code read for this design (`blackbox/hooks.py`, `config.py`, `schema.py`, `api/incidents.py`, `checkout_v1.py`, `analysis.py`, `investigation.py`, `reads.py`, `examples/checkout-demo/*`, and the dashboard components listed in the brief).

### Reusable vs adapter-bound

| Reusable (any FastAPI app, any operation) | Adapter-bound (`checkout_v1` only) |
|---|---|
| Invariant_Rule grammar and `init` validation (`blackbox/invariants.py`) | Fixture derivation (`derive_fixture` per Supported_Invariant) |
| Evaluation in `capture_state`, `inputs=` capture | Templates `TEMPLATE`, `DEBIT_TEMPLATE` and their expected lines |
| Result_Events (`invariant_violation` / `invariant_check`) | Sandbox replay and the bundled `buggy`/`fixed` code |
| Incident creation (existing trigger path) | `classify` / `verdict` for the two Supported_Invariants |
| Dashboard InvariantEvidence callout and labels | Rule-fallback wording beyond the generic violation sentence |

### Resolved open decisions

1. **Only `checkout_debits_once` is registered in the demo.** Its `when` (exactly one new order) is false for a failed checkout, so the `failure` scenario records no Result_Event and keeps trigger `http_5xx` and the `failed_checkout_keeps_balance` path. Trade-off: `failed_checkout_keeps_balance` stays a template-only invariant and is not evaluated live; registering it would add an `invariant_violation` trigger to the failure trace and change which trigger opens the incident in a batch (`incidents.py` picks the lowest sequence).
2. **Input schema key.** Inputs are filtered by `safe_fields["<operation>.input"]`, not `safe_fields[operation]`. Adding `amount` to the `checkout` schema would make every existing pre/post snapshot report `pre.amount` and `post.amount` as missing fields.
3. **Evaluation sees the redacted payload.** The rules run on exactly the payload that is stored, so a result can never be computed from a value that redaction removed.
4. **`when` false wins over missing evidence.** If any `when` Comparison resolves to false, no Result_Event is recorded even if other references are missing. A precondition that is known to be false cannot be made true by more evidence.
5. **Result_Event payload bypasses the user schema** (like `_emit_structural`), because the SDK builds it from already filtered, redacted integers and validated rule strings. It is still redacted and size-checked.
6. **Dashboard "Business invariant violated"** keys on the incident trigger `invariant_violation` plus a status below 500, because the header has the incident row, not the events.
7. **Invariant mismatch uses `unsupported_invariant`.** A generate request whose `invariant_id` differs from the incident's `supported_invariant` returns 422 `unsupported_invariant`, the code that already exists. No new error code.
8. **Legacy vs structured violations.** The API tells them apart by the presence of the `result` key. SDK-built Result_Events always carry `result`; `report_invariant_violation` never adds it.

## Architecture

```mermaid
sequenceDiagram
    participant App as Demo_App /checkout
    participant SDK as blackbox.capture_state
    participant Ev as invariants.evaluate
    participant Q as EventQueue
    participant API as Collector (unchanged)
    participant DB as PostgreSQL
    App->>SDK: capture_state("checkout", pre, post, inputs={"amount"})
    SDK->>SDK: apply_schema(pre/post: "checkout", input: "checkout.input"), redact
    SDK->>Q: state_snapshot {pre, post, input}
    SDK->>Ev: evaluate(rule, redacted payload) per rule
    Ev-->>SDK: None | {invariant_id, result, expected, actual, missing}
    SDK->>Q: domain_event invariant_violation | invariant_check (parent = snapshot)
    Q->>API: POST /api/v1/events/batch
    API->>DB: events row; trigger_of() → incident for invariant_violation only
```

Downstream, `POST /incidents/{id}/tests` picks the template by `invariant_id`, `/tests/{id}/verify` passes `art.invariant_id` into the Job_Spec, and the sandbox re-renders the matching template. Nothing new runs on the server.

## Components and Interfaces

### SDK: `packages/blackbox-sdk/blackbox/invariants.py` (new, stdlib only)

```python
OPS: dict[str, Callable[[int, int], bool]]  # "==" "!=" "<" "<=" ">" ">=" → operator.*
ID = re.compile(r"[a-z0-9_]{1,128}")
REF = re.compile(r"(pre|post|input)\.([A-Za-z0-9_]{1,128})")
MAX_DEPTH = 4
MAX_RULES = 32
MAX_WHEN = 8
MAX_INT = 2**53 - 1  # Safe_Integer bound, also safe for JSON and the dashboard
Rule = Mapping[str, Any]  # validated rule, stored as given (deep-copied)

class RuleError(ValueError): ...  # message: "invariants[<id or index>].<path>: <reason>"

def validate_rules(
    rules: Sequence[object], safe_fields: Mapping[str, Mapping[str, str]]
) -> dict[str, tuple[Rule, ...]]:
    """Rules grouped by operation; raises RuleError on the first invalid rule."""

def evaluate(rule: Rule, snapshot: Mapping[str, Any]) -> dict[str, Any] | None:
    """Result_Event payload, or None when a `when` Comparison is false."""
```

Validation (1.2), each failure a `RuleError` naming the rule id (only if it matches `ID`, else its list index) and the field path, never a value:
- `rules` has at most `MAX_RULES` entries (error path `invariants`);
- rule is a dict with keys ⊆ `{id, operation, when, expect}`, `id`, `operation`, `expect` required, `when` a list (default `[]`) of at most `MAX_WHEN` Comparisons;
- `id` matches `ID` and is unique; `operation` is a key of `safe_fields`;
- Comparison: dict with exactly `{op, left, right}`, `op` in `OPS`;
- Expression: `type(x) is int and abs(x) <= MAX_INT` (so `bool` and huge literals fail), a `REF` string, or a dict with exactly one key `add`|`sub` mapping to a 2-item list; depth ≤ 4 (a literal or ref is depth 1);
- Field_Ref: `pre.f`/`post.f` need `safe_fields[operation][f] == "int"`, `input.f` needs `safe_fields[f"{operation}.input"][f] == "int"`.

Evaluation (2.1 to 2.6), a pure interpreter with no `eval`, `exec`, `compile`, `getattr` or imports driven by rule data:
- `resolve(expr)`: int literal → itself; ref → `snapshot[root][field]` if `type(v) is int and abs(v) <= MAX_INT`, else record the ref in `missing` and return `None`; `add`/`sub` → resolve both sides (so every missing ref is collected), then `a + b` / `a - b`, or `None` if either is `None` or `abs(result) > MAX_INT` (overflow, 2.7).
- For each `when`: if both sides resolve and `OPS[op]` is false → return `None` (4).
- Resolve `expect.left` (actual) and `expect.right` (expected).
- `missing` non-empty or `expected`/`actual` is `None` → `INSUFFICIENT_EVIDENCE` with the values as resolved or `None` (2.2, 2.7). So an overflow is never `VIOLATED`.
- Snapshot roots that are not dicts are treated as empty, so arbitrary JSON-like data never raises.
- Otherwise `PASS` if `OPS[op](actual, expected)`, else `VIOLATED` (2.3).
- Payload: `{"invariant_id", "result", "expected", "actual", "missing"}`; `missing` is sorted and de-duplicated so equal inputs give equal payloads (2.6).

### SDK: `config.py`, `hooks.py` changes

```python
def init(..., invariants: Sequence[Mapping[str, Any]] | None = None, ...) -> SDK
# Config gains: invariants: dict[str, tuple[Rule, ...]] = field(default_factory=dict)
# RuleError is re-raised as ConfigurationError(str(e)) from None.

def capture_state(
    operation: str,
    pre: Mapping[str, Any],
    post: Mapping[str, Any],
    parent_event_id: UUID | None = None,
    inputs: Mapping[str, Any] | None = None,
) -> UUID | None
```

`capture_state` flow:
1. Filter `pre`/`post` with `safe_fields[operation]` as today. If `inputs is not None`, filter it with `safe_fields[f"{operation}.input"]`; declared fields that are absent or wrongly typed are listed as `input.<f>`. With no `.input` schema declared, `input` is `{}` and nothing is listed, so undeclared inputs are never captured.
2. `payload = {"pre", "post"}` plus `"input"` only when `inputs` was passed, so a call without `inputs` and without rules emits exactly today's event (1.5).
3. `snap_id = _enqueue("state_snapshot", ...)`. If `snap_id is None` (dropped), stop: no orphan Result_Events.
4. `redacted = redact(payload)`; for each rule in `config.invariants.get(operation, ())`: `try: r = evaluate(rule, redacted)` and, if `r` is not `None`, `_enqueue("domain_event", "invariant_violation" if r["result"] == "VIOLATED" else "invariant_check", r, None, snap_id)`; `except Exception: count_drop()` (2.5).

`__init__.py` exports nothing new; `invariants` is a keyword of `init`.

### API: `services/api/api/incidents.py` (Req 3.1, 3.5, 3.6)

```python
def confirmed_violation(payload: Mapping[str, Any]) -> bool:
    """Confirmed_Violation shape: result VIOLATED, valid invariant_id,
    Safe_Integer expected/actual (type(x) is int, abs(x) <= 2**53 - 1), missing == []."""
```

`trigger_of` keeps every branch; only the `invariant_violation` branch changes: it returns `"invariant_violation"` when `"result" not in ev.safe_payload` (Legacy_Violation, today's behavior) or `confirmed_violation(ev.safe_payload)`, else `None`. The event is stored either way. `analysis.py` imports `confirmed_violation` so ingestion and analysis use one definition of a confirmed result.

### API: `services/api/api/checkout_v1.py`

```python
INVARIANT = "failed_checkout_keeps_balance"            # unchanged
DEBIT_INVARIANT = "checkout_debits_once"
TEMPLATE = ...                                         # unchanged, byte-identical
DEBIT_TEMPLATE = string.Template(...)                  # below
TEMPLATES = {INVARIANT: TEMPLATE, DEBIT_INVARIANT: DEBIT_TEMPLATE}
EXPECTED_LINES = {INVARIANT: BALANCE_LINE, DEBIT_INVARIANT: DEBIT_LINE}
DEBIT_LINE = "assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE - AMOUNT"

def render(f: dict[str, int], invariant: str = INVARIANT) -> str
def parse_job(raw: bytes) -> dict[str, Any] | None   # invariant must be in TEMPLATES
def classify(r, variant, test_hash, fixture_hash, invariant: str = INVARIANT) -> str
    # FAIL_EXPECTED needs failing_line == EXPECTED_LINES[invariant]
def verdict(b, f, rb, rf, th, fh) -> str
    # `same` also requires rb["code_sha256"] == rf["code_sha256"]
```

VERIFIED, stated in full (6.3): both Run_Results report `test_hash == th` and `fixture_hash == fh`; `rb["variant"] == "buggy"` and `rf["variant"] == "fixed"` (requested = reported); `b == FAIL_EXPECTED`, which `classify` gives only when `failing_line == EXPECTED_LINES[invariant]` for the Artifact's invariant; `f == PASS`; and `rb["code_sha256"] == rf["code_sha256"]`. Any other combination is `NOT_VERIFIED` or `INCONCLUSIVE`.

`failing_line`, `validate_fixture`, hashes and `redact_output` are unchanged. Defaults keep every current caller and test valid. `DEBIT_TEMPLATE` body (same header, same three slots):

```python
def test_checkout_debits_once(checkout_db, lose_commit_ack):
    db.seed_user(balance=INITIAL_BALANCE)
    with db.connect() as conn:
        for _ in range(INITIAL_ORDERS):
            db.insert_order(conn, db.SEED_USER_ID, 1)
        conn.commit()
    client = TestClient(create_app(os.environ["CHECKOUT_VARIANT"]))
    lose_commit_ack.enable()
    response = client.post(
        "/checkout", json={"user_id": db.SEED_USER_ID, "amount": AMOUNT}
    )
    assert response.status_code == 200
    assert db.count_orders(db.SEED_USER_ID) == INITIAL_ORDERS + 1
    assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE - AMOUNT
```

On buggy the first two asserts pass and the Debit_Assertion fails (6.4).

### API: `analysis.py`

- `_parts(evs)` is unchanged (it stays the checkout helper for the failed-checkout branches).
- New `_violations(evs, invariant_id=None) -> list[tuple[Any, Any | None]]`: every `invariant_violation` domain event with `confirmed_violation(e.safe_payload)` (and matching `invariant_id` if given), paired with the `state_snapshot` in `evs` whose `event_id == e.parent_event_id` (any operation), or `None`. `evs` is the project- and trace-scoped timeline, so a parent outside the trace or project is never found.
- `rule_fallback(evs)`: new first branch, generic for any operation. If `_violations(evs)` has a pair with a snapshot, the first one by Timeline_Order gives `root_cause = f"Hypothesis: business invariant {id} was violated. Expected {expected}, actual {actual} (difference {actual - expected}) while the request returned HTTP {status}."` (`status` from the last Request_End, the clause omitted if absent), `evidence_event_ids = [result.event_id, snap.event_id]`, `confidence = "medium"`, generic `suggested_fix` ("Check retries and repeated writes on the code path that changes these fields."). A Confirmed_Violation without a resolvable parent falls through. The existing non-atomic-debit branch and the insufficient-evidence fallback are unchanged (5.6).
- `derive_fixture(evs, completeness, invariant: str = INVARIANT)` stays checkout-only and separate from the fallback. The current body is the `INVARIANT` branch, unchanged. The `DEBIT_INVARIANT` branch (5.2) requires: `completeness == "complete"`; exactly one pair from `_violations(evs, DEBIT_INVARIANT)`, its snapshot not `None` and of operation `checkout`; integer `pre.balance`, `pre.order_count`, `post.balance`, `post.order_count`, `input.amount`; `post.order_count == pre.order_count + 1`; result `expected == pre.balance - input.amount` and `actual == post.balance` (recomputed, so contradictory evidence is rejected); `route == "/checkout"`; `status == 200`. It returns `validate_fixture({"initial_balance": pre.balance, "amount": input.amount, "initial_orders": pre.order_count})`, which also bounds `input.amount`. `post.balance` is read only for the consistency check, never for the amount (5.3).

### API: `investigation.py`, `schemas/investigation.py`

```python
INVARIANT_TEXT = {
    INVARIANT: "A failed checkout leaves balance and order count unchanged",
    DEBIT_INVARIANT: "A successful checkout debits the balance once, by the order amount",
}

def supported_invariant(incident_invariant_id: str | None) -> str | None:
    """None id (http_5xx/exception incidents) → INVARIANT; a TEMPLATES key → itself; else None."""
```

- `generate_test`: the approval check stays first; the static `!= INVARIANT` check is replaced by one inside the session, after `_owned_trace` (unchanged), plus a select of `incidents.c.invariant_id` for the same project and incident; `body.invariant_id != supported_invariant(incident_invariant_id)` → 422 `unsupported_invariant` (this covers ids outside `TEMPLATES` and a valid id that does not match the incident); `derive_fixture(evs, completeness, body.invariant_id)`; `render(fx, body.invariant_id)`; store `invariant_id=body.invariant_id`.
- `run_variant`: Job_Spec `"invariant": art.invariant_id`. `verify_test`: `classify(r, v, art.test_hash, art.fixture_hash, art.invariant_id)`.
- `get_investigation`: also selects `incidents.c.invariant_id` and returns `supported_invariant`.
- `_artifact_view`: `invariant_text=INVARIANT_TEXT[t.invariant_id]`.
- Schemas: `ArtifactView.invariant_id: Literal["failed_checkout_keeps_balance", "checkout_debits_once"]`; `Investigation.supported_invariant: Literal[...] | None`.

### API: `reads.py` activity (Req 8)

`window(col)` becomes `and_(col >= start, col <= now)`. Since `last <= now < end`, this only removes future stamps; buckets, `start`, `end` and the response shape are unchanged.

### API: migration `0004_invariant_artifacts.py`

Replaces the `test_artifacts` CHECK `invariant_id = 'failed_checkout_keeps_balance'` with `invariant_id IN ('failed_checkout_keeps_balance','checkout_debits_once')` (constraint looked up by name `test_artifacts_invariant_id_check`); `tables.py` mirrors it. No other schema change: Result_Events are ordinary `events` rows.

### Demo: `examples/checkout-demo`

- `failure.py`: `FailureToggle.__init__(self, override: ContextVar[bool | None])`; `fail_order_insert = FailureToggle(request_override)` (unchanged behavior); new `ack_override` ContextVar, `class CommitAckLost(Exception)`, `lose_commit_ack = FailureToggle(ack_override)`.
- `db.py`: `commit(conn, attempt: int) -> None` commits, then raises `CommitAckLost` when `attempt == 0 and lose_commit_ack.is_enabled()` (the write is durable, only the acknowledgement is lost). `insert_order(conn, user_id, amount, order_id: str | None = None)`; new `order_exists(conn, order_id) -> bool`.
- `buggy/service.py`: the debit runs in `for attempt in range(2)` with `db.commit(conn, attempt)`; on `CommitAckLost` it retries the same `UPDATE` (the bug: no idempotency). The order insert then commits as today. Result with injection: one order, balance 200000. Without injection the behavior is today's, so the failure scenario still leaves 350000.
- `fixed/service.py`: `order_id = str(uuid4())` once per call; each attempt opens one transaction, returns early if `order_exists(conn, order_id)`, else debits, inserts the order with `order_id` and calls `db.commit(conn, attempt)`. Result with injection: one order, balance 350000. A failed insert still rolls back to 500000.
- `app.py`: `SAFE_FIELDS["checkout.input"] = {"amount": "int"}`; `DEBIT_RULE` (below); `blackbox.init(..., invariants=[DEBIT_RULE])`; `capture_state("checkout", pre=..., post=..., inputs={"amount": body.amount})`. The route catches nothing new, because `CommitAckLost` never escapes a service (each service retries at most once and the injection fires only on attempt 0).
- `demo.py`: `TriggerBody.scenario: Literal["success", "failure", "double_charge"]`; also sets `failure.ack_override.set(body.scenario == "double_charge")` and resets it in the same `finally`.
- `testing.py`: fixture `lose_commit_ack` yields `failure.lose_commit_ack`, disabled on teardown.
- `replay.py`: `code = c.render(fixture, job["invariant"])`. Sandbox limits and the Compose service are unchanged (6.5).

### Dashboard: `apps/dashboard`

- `lib/types.ts`: `Scenario` adds `"double_charge"`; `SupportedInvariant` union; `TestArtifact.invariant_id: SupportedInvariant`; `Investigation.supported_invariant: SupportedInvariant | null`.
- `app/api/demo/trigger/route.ts`: `oneOf("success", "failure", "double_charge")`.
- `lib/poll.ts`: `needsIncident(scenario, variant) = scenario === "failure" || (scenario === "double_charge" && variant === "buggy")`; `isTraceReady(s, scenario, variant)` and the `href` use it; `pollTrace` takes `variant`.
- `components/DemoPanel.tsx`: one more radio option `{ value: "double_charge", label: "Double charge", hint: "A lost commit acknowledgement makes checkout retry" }`; passes `variant` to `pollTrace`. New pure `overcharge(result, price): { charged: number; extra: number } | null`, non-null iff `http_status < 500`, `order_count > 0` and `charged = balance_before - balance_after > price` (`extra = charged - price`). When non-null, `ResultCard` shows an incident-toned line in place of the success line: `HTTP 200 · order created · charged Rp 300,000 — Rp 150,000 more than the price` (status and amounts from the response, `price = SCENARIO.price`). `outcome` and `consequence` are unchanged (7.7).
- `lib/invariants.ts` (new): `invariantResults(events: EventView[]): InvariantResult[]` keeps `domain_event`s with operation `invariant_violation`|`invariant_check`, a string `invariant_id` and a known `result`; `expected`/`actual` are kept only if `Number.isSafeInteger`, else `null`; `snapshotStep` is the index of the `state_snapshot` whose `event_id` equals `parent_event_id`, else `null`; `difference = actual - expected` when both are integers.
- `components/InvariantEvidence.tsx` (new): one card per result with invariant id, result label (`Violated`, `Passed`, `Insufficient evidence`), expected, actual, difference and a `<button>` "Snapshot at step N" calling `onSelect(snapshotStep)`. Text-only rendering; `Insufficient evidence` uses the neutral tone and shows no difference (7.4).
- `components/TraceExplorer.tsx`: new prop `completeness` (both pages pass `trace.completeness`, already fetched); `results.length > 0 ? <InvariantEvidence results={results} onSelect={select} /> : <StateCorruption snapshot={snapshot} supported={failedCheckoutEvidence(events, completeness)} />` (7.2). `StateDiff` always shows the neutral recorded state.
- `lib/diff.ts` (7.8): `detectCorruption(pre, post)` is tightened: `balance` and `order_count` must be safe integers on both sides, `order_count` equal and `post.balance < pre.balance`; an absent `order_count` no longer qualifies. New `failedCheckoutEvidence(events, completeness): boolean` is true only for `completeness === "complete"`, exactly one `state_snapshot` with operation `checkout`, and a last `request_end` whose `status_code` is an integer ≥ 500. `StateCorruption` renders only when `supported` and `detectCorruption` both hold and the snapshot is that checkout snapshot; otherwise it renders nothing.
- `components/VerificationPanel.tsx` (7.9): `balanceEvidence(test, v)` keeps the strict `test.id === v.test_artifact_id` association and computes `expected` by `test.invariant_id`: `failed_checkout_keeps_balance` → `fixture.initial_balance`; `checkout_debits_once` → `fixture.initial_balance - fixture.amount`; anything else or a non-safe-integer → `null`. `assertionBalances` also accepts `assert <int> == (<int> - <int>)` (pytest's rendering of the Debit_Assertion) with `expected = a - b`; `buggyActual` is set only when the parsed expected equals the computed `expected`. `BalancePanel` heading and "Expected" note follow the invariant ("fixture initial_balance" or "fixture initial_balance − amount"); no measured balance is ever derived from anything else.
- `components/IncidentHeader.tsx`: when `incident.trigger === "invariant_violation"` and the status is below 500, a text label `HTTP {status} · Business invariant violated` beside the trigger badge (7.3).
- `components/InvestigationPanel.tsx`: `INVARIANT_ID` becomes `inv.supported_invariant`; `requestTest(incidentId, approved, invariantId)`; a local `INVARIANT_TEXT` map gives the text before a test exists; when `supported_invariant` is `null`, Approve/Generate are disabled with the text "Replay not supported for this invariant" (7.5).

## Data Models

**Invariant_Rule** (the demo rule):

```python
DEBIT_RULE = {
    "id": "checkout_debits_once",
    "operation": "checkout",
    "when": [{"op": "==", "left": "post.order_count",
              "right": {"add": ["pre.order_count", 1]}}],
    "expect": {"op": "==", "left": "post.balance",
               "right": {"sub": ["pre.balance", "input.amount"]}},
}
```

**State_Snapshot payload** (`state_snapshot`, operation `checkout`):

```json
{"pre": {"balance": 500000, "order_count": 0},
 "post": {"balance": 200000, "order_count": 1},
 "input": {"amount": 150000}}
```

`missing_fields` lists `pre.<f>`, `post.<f>` and `input.<f>` entries. `input` is absent when `inputs` is not passed.

**Result_Event** (`domain_event`, `parent_event_id` = snapshot `event_id`):

| result | operation | payload example |
|---|---|---|
| `VIOLATED` | `invariant_violation` | `{"invariant_id": "checkout_debits_once", "result": "VIOLATED", "expected": 350000, "actual": 200000, "missing": []}` |
| `PASS` | `invariant_check` | same keys, `expected == actual` under `op` |
| `INSUFFICIENT_EVIDENCE` | `invariant_check` | `{"invariant_id": "checkout_debits_once", "result": "INSUFFICIENT_EVIDENCE", "expected": null, "actual": 200000, "missing": ["input.amount"]}` |

`missing_fields` of a Result_Event is `null`. The API stores it unchanged; `trigger_of` maps only `invariant_violation` to an incident and `_invariant_id` reads `invariant_id` (both existing).

**Job_Spec**: keys unchanged; `invariant` ∈ `TEMPLATES`. **Run_Result**: unchanged.

**Investigation response**: `{analysis, test, verification, replay_enabled, supported_invariant}`.

**Demo outcomes** (balance 500000, amount 150000):

| scenario | variant | HTTP | balance after | orders | Result_Event | incident trigger |
|---|---|---|---|---|---|---|
| success | buggy/fixed | 200 | 350000 | 1 | PASS | none |
| failure | buggy | 500 | 350000 | 0 | none (`when` false) | http_5xx |
| failure | fixed | 500 | 500000 | 0 | none | http_5xx |
| double_charge | buggy | 200 | 200000 | 1 | VIOLATED (350000 vs 200000) | invariant_violation |
| double_charge | fixed | 200 | 350000 | 1 | PASS | none |

## Correctness Properties

*A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees.*

After reflection, criteria 2.1, 2.3, 2.4 and 2.6 form one reference-model check (CP-2). The classify-by-line rule (6.2) folds into the VERIFIED gate (CP-6). Byte-identity of the failed-checkout template (5.4) is a golden example test. CP-8 is added for 1.5, which no requirements CP covered.

### Property 1: Missing evidence is never a violation (CP-1, `prop_missing_never_violated`)

For any valid rule and any snapshot in which at least one referenced field is absent or not a Safe_Integer (including `bool`, float, string, nested value, `abs(x) > MAX_INT`), `evaluate` returns `None` or a payload with result `INSUFFICIENT_EVIDENCE` that lists every unresolved reference in `missing`; and for any snapshot where an `add`/`sub` result exceeds `MAX_INT` in magnitude, the affected value is `None` and the result is `INSUFFICIENT_EVIDENCE` or `None`. It never returns `VIOLATED` in either case.

**Validates: Requirements 2.2, 2.5, 2.7, 7.4**

### Property 2: Evaluation matches a reference model (CP-2, `prop_eval_model`)

For any valid rule and any snapshot whose referenced fields are all integers, `evaluate(rule, snap)` equals the result of a direct Python evaluation of the same `when` and `expect` Comparisons over the same integers: `None` if some `when` is false, otherwise `PASS`/`VIOLATED` with `expected` = right and `actual` = left; evaluating twice gives equal payloads.

**Validates: Requirements 2.1, 2.3, 2.4, 2.6**

### Property 3: Rule grammar is closed (CP-3, `prop_rule_validation`)

For any JSON-like value given as an `invariants` entry (and any list length up to `MAX_RULES + 1`), `init` either accepts it and the rule is in the Glossary grammar within the Rule_Limits and Safe_Integer literal bound, or raises `ConfigurationError` whose message contains no string or number planted in the value; for any accepted rule and any JSON-like snapshot, `evaluate` returns without raising.

**Validates: Requirements 1.1, 1.2, 1.3, 2.5**

### Property 4: One incident per violated trace (CP-4, `prop_violation_single_incident`)

For any arrival order and repetition of a trace's events containing Result_Events, the store holds one row per `(project_id, event_id)` and exactly one incident when at least one Confirmed_Violation or Legacy_Violation is present; with only `invariant_check` results, malformed structured `invariant_violation` payloads (any `result` other than a well-formed `VIOLATED`) and no other trigger, it holds no incident.

**Validates: Requirements 3.1, 3.2, 3.3, 3.5, 3.6**

### Property 5: Amount comes from inputs (CP-5, `prop_amount_from_input`)

For any Checkout_Snapshot with integer `input.amount = a` and any `post.balance`, `derive_fixture(evs, completeness, "checkout_debits_once")` returns either `None` or a Fixture with `amount == a`; it returns `None` whenever any required evidence of 5.2 is removed, a second conflicting Debit_Invariant Result_Event is added, the result's parent is changed, or its `expected`/`actual` disagree with the recomputation from the snapshot and input.

**Validates: Requirements 5.1, 5.2, 5.3**

### Property 6: VERIFIED gate with fingerprints (CP-6, `prop_verified_requires_match`)

For all Run_Result pairs, invariants, outcomes, variants, hashes and Code_Fingerprints, `classify` returns `FAIL_EXPECTED` only when `failing_line == EXPECTED_LINES[invariant]`, and `verdict` returns `VERIFIED` iff buggy is `FAIL_EXPECTED`, fixed is `PASS`, the reported variants match, both hashes match the Artifact and `rb["code_sha256"] == rf["code_sha256"]`.

**Validates: Requirements 6.2, 6.3**

### Property 7: Activity excludes the future (CP-7, `prop_activity_no_future`)

For any set of traces, incidents, request_end events and verifications stamped at offsets relative to the injected clock's now, the Activity counts include exactly the records stamped within `[start, now]`.

**Validates: Requirements 8.1**

### Property 8: No rules, no change (`prop_no_rules_unchanged`)

For any `pre` and `post` mappings and an SDK initialised without `invariants`, `capture_state(op, pre, post)` enqueues exactly one `state_snapshot` whose payload keys are `{"pre", "post"}` and whose content equals the pre-feature filter-then-redact output.

**Validates: Requirements 1.5**

## Error Handling

| Where | Condition | Behavior |
|---|---|---|
| `init` | invalid rule (1.2) | `ConfigurationError("invariants[<id or index>].<path>: <reason>")`; no values in the message |
| `capture_state` | snapshot dropped | no Result_Events (no orphan parent) |
| `capture_state` | `evaluate` raises, queue full | `count_drop()`; no `VIOLATED`; response and original exception untouched |
| Collector | Result_Event too large/deep, NUL, foreign `project_id` | existing 413/422 paths, unchanged |
| `init` | more than 32 rules, more than 8 `when`, literal beyond `MAX_INT` | `ConfigurationError` as above |
| `evaluate` | field beyond `MAX_INT`, `add`/`sub` overflow | `INSUFFICIENT_EVIDENCE`, never `VIOLATED` |
| Collector | `invariant_violation` with a `result` key that is not a Confirmed_Violation | stored, no incident |
| Collector | Legacy_Violation (no `result` key) | incident as today |
| `POST /incidents/{id}/tests` | `invariant_id` ≠ the incident's `supported_invariant` (includes ids outside `TEMPLATES`) | 422 `unsupported_invariant`, no Artifact |
| same | evidence of 5.2 missing or contradictory (parent missing, conflicting results, expected/actual ≠ recomputation), fixture out of limits | 422 `insufficient_evidence`, no Artifact |
| `/tests/{id}/verify` | fingerprints differ, wrong line, other failures | `INCONCLUSIVE` or `NOT_VERIFIED`, never `VERIFIED` |
| Sandbox | unknown `invariant`, bad hashes | existing `invalid_job` / `hash_mismatch` |
| Demo services | `CommitAckLost` | retried once inside the service; never reaches the route |
| Dashboard | malformed Result_Event payload | skipped by `invariantResults`; non-integer values shown as "—" |
| Dashboard | failed-checkout evidence incomplete (7.8) | neutral recorded state, no "State corruption" |
| Verification_Panel | unknown invariant, other artifact, unparsable or mismatched assertion | "Not available" |

## Testing Strategy

Unit tests cover examples, edge cases and wiring; Hypothesis covers CP-1 to CP-8. Hypothesis runs under the repo profiles (`HYPOTHESIS_PROFILE=ci` → `max_examples=200`, local 50, per the testing steering); each property is one test tagged `# Feature: business-invariant-engine, Property N: <title>`. PBT does not apply to the dashboard rendering and demo wiring; they get example tests.

| File | New / extended | Covers |
|---|---|---|
| `tests/unit/test_sdk_invariants.py` | new | inventory rule `post.stock >= 0`: PASS, VIOLATED, INSUFFICIENT_EVIDENCE (9.1); one `ConfigurationError` per 1.2 case; AST scan for `eval`/`exec`/`compile`/`getattr`/`__import__` (1.3); `inputs` filtered and redacted (1.4); raising evaluator → drop counted (2.5) |
| `tests/property/test_sdk_invariants.py` | new | CP-1, CP-2, CP-3, CP-8 |
| `tests/unit/test_checkout_v1.py` | extended | debit render; golden SHA-256 of `render(fx)` for the failed template captured before the change (5.4); `parse_job` accepts both invariants and rejects others |
| `tests/unit/test_checkout_v1_verdict.py` | extended | fingerprint mismatch → not VERIFIED |
| `tests/property/test_investigation_props.py` | extended | CP-5; CP-6 (update `test_prop_verified_requires_match` generators so VERIFIED pairs share `code_sha256`) |
| `tests/unit/test_analysis.py` | extended | rule fallback for VIOLATED (5.6); debit `derive_fixture` 422 cases (5.2) |
| `tests/property/test_incident.py` | extended | CP-4 (add Result_Events to the generated scenarios) |
| `tests/integration/test_invariant_incidents.py` | new | HTTP 200 VIOLATED incident; PASS and INSUFFICIENT with no incident; cross-project isolation of Result_Events and incidents (9.2); generate 201/422 paths and `supported_invariant` |
| `tests/integration/test_activity.py`, `tests/property/test_overview.py` | extended | record at now counted, now + 1 µs excluded (9.4); CP-7 |
| `tests/unit/test_checkout_service.py`, `tests/unit/test_demo.py` | extended | double charge buggy 200000 / fixed 350000, one order; success and failure unchanged (4.1, 4.2, 4.5); `double_charge` accepted |
| `tests/integration/test_demo_trigger.py` | extended | double charge through SDK, collector, PostgreSQL (4.3, 4.4) |
| `tests/unit/test_replay_invariants.py` | new | host subprocess `run_job` for each Supported_Invariant, 5 repeats: buggy `FAIL_EXPECTED`, fixed `PASS` (9.3) |
| `tests/security/test_leakage.py` | extended | `SEEDED-SECRET-<n>` in `pre`, `post`, `inputs` never stored or returned (9.5) |
| `apps/dashboard/lib/invariants.test.ts`, `components/InvariantEvidence.test.tsx` | new | parsing, labels, snapshot link, insufficient-evidence rendering (7.2, 7.4) |
| `lib/poll.test.ts`, `components/DemoPanel.test.ts`, `components/InvestigationPanel.test.tsx`, `app/api/demo/trigger/route.test.ts` | extended | `needsIncident` table (7.1), `supported_invariant` request and null text (7.5), BFF allowlist, `overcharge` (7.7), `balanceEvidence` per invariant (7.9) |
| `lib/diff.test.ts` | intentional change | visual-redesign Property 5 model tightened to integer `balance`/`order_count` on both sides; `failedCheckoutEvidence` examples (7.8) |
| `tests/integration/test_invariant_incidents.py` | new (also) | malformed structured violation → no incident; Legacy_Violation → incident (3.5, 3.6); invariant mismatch → 422 (5.5); contradictory evidence → 422 (5.2) |

Existing tests that may need fixture updates because behavior intentionally changes: success-scenario event counts (one extra `invariant_check` event), `ArtifactView`/`TestArtifact` literal types, migration tests for the new CHECK, and `test_prop_verified_requires_match`. README gains the reusable / adapter-bound table above (9.6).
