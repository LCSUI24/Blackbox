"""Invariant incidents on real PostgreSQL: Result_Events, Legacy_Violations,
`supported_invariant`, generation and verification by invariant, isolation.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 4.4, 5.1, 5.2, 5.5, 6.2,
7.5, 9.2**

Events have the exact shapes the demo and SDK emit (see
tests/unit/test_checkout_instrumented.py::test_double_charge_trace).
"""

from typing import Any
from uuid import UUID

import pytest
from api.checkout_v1 import DEBIT_LINE, fixture_json, render, sha256
from api.keys import hash_key

from tests.integration import test_investigation_api as shared
from tests.integration.test_investigation_api import (
    B_READ_KEY,
    CODE_SHA,
    KEY,
    READ_KEY,
    Env,
    Replay,
    _artifact_count,
    _bearer,
    _sql,
    _verify,
)

# Shared fixtures: the http_5xx incident env, replay dirs and the real sandbox.
env, replay, sandbox = shared.env, shared.replay, shared.sandbox

DEBIT = "checkout_debits_once"
FAILED = "failed_checkout_keeps_balance"
B_KEY = "bbk_test_b000000000000000000000000000000000000000000"
FX = {"initial_balance": 500_000, "amount": 150_000, "initial_orders": 0}
DEBIT_TEXT = "A successful checkout debits the balance once, by the order amount"
VIOLATED = {
    "invariant_id": DEBIT,
    "result": "VIOLATED",
    "expected": 350_000,
    "actual": 200_000,
    "missing": [],
}
PASSED = {**VIOLATED, "result": "PASS", "actual": 350_000}
INSUFFICIENT = {
    "invariant_id": DEBIT,
    "result": "INSUFFICIENT_EVIDENCE",
    "expected": None,
    "actual": 200_000,
    "missing": ["input.amount"],
}
UNKNOWN = "00000000-0000-0000-0000-00000000ffff"


def _ids(trace_n: int) -> tuple[str, list[str]]:
    return str(UUID(int=trace_n)), [str(UUID(int=(trace_n << 8) + n)) for n in range(6)]


def _ev(
    trace_n: int,
    n: int,
    type_: str,
    op: str,
    payload: dict[str, Any],
    missing: list[str] | None = None,
    parent: str | None = None,
) -> dict[str, Any]:
    trace, ids = _ids(trace_n)
    return {
        "event_id": ids[n],
        "trace_id": trace,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": op,
        "safe_payload": payload,
        "missing_fields": missing,
        "parent_event_id": parent,
    }


def _end(trace_n: int, n: int, status: int = 200) -> dict[str, Any]:
    p = {"method": "POST", "route": "/checkout", "status_code": status}
    return _ev(trace_n, n, "request_end", "POST /checkout", {**p, "duration_ms": 3})


def _checkout(
    trace_n: int,
    results: list[tuple[str, dict[str, Any]]],
    post: int = 200_000,
    inp: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """request_start, checkout snapshot, Result_Events (parent = snapshot), end."""
    inp = {"amount": 150_000} if inp is None else inp
    _, ids = _ids(trace_n)
    snap = {
        "pre": {"balance": 500_000, "order_count": 0},
        "post": {"balance": post, "order_count": 1},
        "input": inp,
    }
    missing = [] if inp else ["input.amount"]
    evs = [
        _ev(trace_n, 1, "request_start", "POST", {}),
        _ev(trace_n, 2, "state_snapshot", "checkout", snap, missing),
    ]
    for i, (op, payload) in enumerate(results):
        evs.append(_ev(trace_n, 3 + i, "domain_event", op, payload, parent=ids[2]))
    return [*evs, _end(trace_n, 3 + len(results))]


def _post(e: Env, events: list[dict[str, Any]], key: str = KEY) -> None:
    r = e.client.post(
        "/api/v1/events/batch", json={"events": events}, headers=_bearer(key)
    )
    assert r.status_code == 202, r.text


def _incidents(e: Env, trace_n: int) -> list[Any]:
    rows: list[Any] = _sql(
        e.engine,
        "SELECT id, project_id, status, trigger, invariant_id FROM incidents "
        "WHERE trace_id = :t",
        t=UUID(int=trace_n),
    )
    return rows


def _stored(e: Env, trace_n: int) -> dict[int, Any]:
    rows = _sql(
        e.engine,
        "SELECT sequence, safe_payload FROM events WHERE trace_id = :t",
        t=UUID(int=trace_n),
    )
    return {r.sequence: r.safe_payload for r in rows}


def _iid(e: Env, trace_n: int) -> str:
    (row,) = _incidents(e, trace_n)
    return str(row.id)


def _call(e: Env, verb: str, iid: str, leaf: str, body: Any = None) -> Any:
    return e.client.request(
        verb, f"/api/v1/incidents/{iid}/{leaf}", json=body, headers=_bearer(READ_KEY)
    )


def _approve(invariant_id: str) -> dict[str, Any]:
    return {"invariant_id": invariant_id, "approved": True}


def test_http_200_violation_opens_one_incident(env: Env) -> None:
    events = _checkout(0x201, [("invariant_violation", VIOLATED)])
    _post(env, events)
    _post(env, events)  # re-post: still one incident and one row per event
    (row,) = _incidents(env, 0x201)
    print("HTTP 200 incident row:", dict(row._mapping))  # evidence for the report
    assert (row.status, row.trigger, row.invariant_id) == (
        "OPEN",
        "invariant_violation",
        DEBIT,
    )
    stored = _stored(env, 0x201)
    assert stored == {ev["sequence"]: ev["safe_payload"] for ev in events}
    assert stored[4]["status_code"] == 200
    (t,) = _sql(
        env.engine, "SELECT completeness FROM traces WHERE id = :t", t=UUID(int=0x201)
    )
    assert t.completeness == "complete"


@pytest.mark.parametrize(
    ("result", "post", "inp"),
    [(PASSED, 350_000, None), (INSUFFICIENT, 200_000, {})],
    ids=["pass", "insufficient_evidence"],
)
def test_check_results_open_no_incident(
    env: Env, result: dict[str, Any], post: int, inp: dict[str, int] | None
) -> None:
    events = _checkout(0x202, [("invariant_check", result)], post, inp)
    _post(env, events)
    assert _stored(env, 0x202) == {ev["sequence"]: ev["safe_payload"] for ev in events}
    assert _incidents(env, 0x202) == []


def _without(d: dict[str, Any], k: str) -> dict[str, Any]:
    return {x: v for x, v in d.items() if x != k}


@pytest.mark.parametrize(
    "payload",
    [
        {**VIOLATED, "result": "PASS"},
        {**VIOLATED, "result": None},
        {**VIOLATED, "expected": "350000"},
        {**VIOLATED, "expected": True},
        {**VIOLATED, "actual": 2**53},
        {**VIOLATED, "expected": -(2**53)},
        {**VIOLATED, "missing": ["input.amount"]},
        _without(VIOLATED, "invariant_id"),
        _without(VIOLATED, "missing"),
    ],
    ids=[
        "result_pass",
        "result_null",
        "expected_str",
        "expected_bool",
        "actual_too_big",
        "expected_too_small",
        "missing_nonempty",
        "no_invariant_id",
        "no_missing",
    ],
)
def test_malformed_structured_violation_stored_no_incident(
    env: Env, payload: dict[str, Any]
) -> None:
    events = _checkout(0x203, [("invariant_violation", payload)])
    _post(env, events)
    assert _stored(env, 0x203)[3] == payload
    assert _incidents(env, 0x203) == []


def _legacy(trace_n: int) -> list[dict[str, Any]]:
    """As `report_invariant_violation("balance_preserved", {"expected": ...})`
    writes it under a schema declaring `expected`: no `result` key."""
    payload = {"expected": 500_000, "invariant_id": "balance_preserved"}
    return [
        _ev(trace_n, 1, "request_start", "POST", {}),
        _ev(trace_n, 2, "domain_event", "invariant_violation", payload, []),
        _end(trace_n, 3),
    ]


def test_legacy_violation_opens_incident(env: Env) -> None:
    _post(env, _legacy(0x204))
    (row,) = _incidents(env, 0x204)
    assert (row.trigger, row.invariant_id) == (
        "invariant_violation",
        "balance_preserved",
    )


def test_supported_invariant_values(env: Env) -> None:
    _post(env, _checkout(0x205, [("invariant_violation", VIOLATED)]))
    _post(env, _legacy(0x206))
    cases = [
        (env.incident_id, FAILED),  # http_5xx incident from the env fixture
        (_iid(env, 0x205), DEBIT),
        (_iid(env, 0x206), None),
    ]
    for iid, expected in cases:
        r = _call(env, "GET", iid, "investigation")
        assert r.status_code == 200, r.text
        assert r.json()["supported_invariant"] == expected
    # null: neither template is accepted
    legacy = _iid(env, 0x206)
    for inv in (FAILED, DEBIT):
        r = _call(env, "POST", legacy, "tests", _approve(inv))
        assert r.status_code == 422
        assert r.json()["error"]["code"] == "unsupported_invariant"
    assert _artifact_count(env) == 0


def test_generate_debit_test(env: Env) -> None:
    _post(env, _checkout(0x207, [("invariant_violation", VIOLATED)]))
    iid = _iid(env, 0x207)
    r = _call(env, "POST", iid, "tests", _approve(DEBIT))
    assert r.status_code == 201, r.text
    body = r.json()
    code = render(FX, DEBIT)
    assert body["code"] == code
    assert body["fixture"] == FX
    assert body["test_hash"] == sha256(code.encode())
    assert body["fixture_hash"] == sha256(fixture_json(FX))
    assert (body["invariant_id"], body["invariant_text"]) == (DEBIT, DEBIT_TEXT)
    (row,) = _sql(env.engine, "SELECT invariant_id, code FROM test_artifacts")
    assert (row.invariant_id, row.code) == (DEBIT, code)
    inv = _call(env, "GET", iid, "investigation").json()
    assert inv["test"]["invariant_id"] == DEBIT


def _assert_still_readable(e: Env, iid: str) -> None:
    assert _call(e, "POST", iid, "analysis").status_code == 201
    r = _call(e, "GET", iid, "investigation")
    assert r.status_code == 200
    assert r.json()["test"] is None and r.json()["analysis"] is not None


@pytest.mark.parametrize(
    ("incident", "requested"),
    [("debit", FAILED), ("http_5xx", DEBIT), ("debit", "other"), ("http_5xx", "x")],
)
def test_unsupported_invariant(env: Env, incident: str, requested: str) -> None:
    _post(env, _checkout(0x208, [("invariant_violation", VIOLATED)]))
    iid = _iid(env, 0x208) if incident == "debit" else env.incident_id
    r = _call(env, "POST", iid, "tests", _approve(requested))
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "unsupported_invariant"
    assert _artifact_count(env) == 0
    _assert_still_readable(env, iid)


@pytest.mark.parametrize(
    "results",
    [
        # expected disagrees with pre.balance - input.amount
        [("invariant_violation", {**VIOLATED, "expected": 300_000})],
        # a second, conflicting debit result on the same snapshot
        [("invariant_violation", VIOLATED), ("invariant_check", PASSED)],
    ],
    ids=["expected_mismatch", "conflicting_result"],
)
def test_contradictory_evidence(
    env: Env, results: list[tuple[str, dict[str, Any]]]
) -> None:
    _post(env, _checkout(0x209, results))
    iid = _iid(env, 0x209)
    r = _call(env, "POST", iid, "tests", _approve(DEBIT))
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "insufficient_evidence"
    assert _artifact_count(env) == 0
    _assert_still_readable(env, iid)


def test_verify_debit_verified_with_real_sandbox(replay: Replay, sandbox: None) -> None:
    e = replay.env
    _post(e, _checkout(0x20A, [("invariant_violation", VIOLATED)]))
    art = _call(e, "POST", _iid(e, 0x20A), "tests", _approve(DEBIT)).json()
    r = _verify(e, art["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    b, f = body["buggy"], body["fixed"]
    print("debit verification:", body["verdict"], b["failing_line"], b["code_sha256"])
    print("fixed fingerprints:", f["code_sha256"])
    assert (b["outcome"], f["outcome"]) == ("FAIL_EXPECTED", "PASS"), (b, f)
    assert body["verdict"] == "VERIFIED"
    assert b["failing_line"] == DEBIT_LINE
    assert b["code_sha256"] == f["code_sha256"] == CODE_SHA
    for run, variant in ((b, "buggy"), (f, "fixed")):
        assert (run["variant"], run["status"]) == (variant, "ran")
        assert (run["test_hash"], run["fixture_hash"]) == (
            art["test_hash"],
            art["fixture_hash"],
        )
    assert list(replay.inbox.iterdir()) == []


def _a_rows(e: Env, project_id: UUID) -> list[str]:
    return [
        r[0]
        for table in ("events", "traces", "incidents", "analyses", "test_artifacts")
        for r in _sql(
            e.engine,
            f"SELECT row_to_json(t)::text FROM {table} t "  # noqa: S608 - fixed names
            "WHERE project_id = :p ORDER BY 1",
            p=project_id,
        )
    ]


def test_project_b_isolation(env: Env) -> None:
    events = _checkout(0x20B, [("invariant_violation", VIOLATED)])
    _post(env, events)
    a_iid = _iid(env, 0x20B)
    (a,) = _sql(env.engine, "SELECT id FROM projects")
    _sql(
        env.engine,
        "INSERT INTO projects (name, key_hash, read_key_hash) VALUES ('b', :k, :r)",
        k=hash_key(B_KEY),
        r=hash_key(B_READ_KEY),
    )
    before = _a_rows(env, a.id)
    # B tries to attach a Result_Event to A's trace, parented to A's snapshot.
    _, ids = _ids(0x20B)
    attach = {**events[2], "event_id": str(UUID(int=0xB0B)), "sequence": 5}
    assert attach["parent_event_id"] == ids[2]
    r = env.client.post(
        "/api/v1/events/batch", json={"events": [attach]}, headers=_bearer(B_KEY)
    )
    assert r.status_code == 409  # existing trace-ownership check
    assert r.json()["error"]["code"] == "trace_conflict"
    assert _a_rows(env, a.id) == before
    (n,) = _sql(
        env.engine, "SELECT count(*) AS n FROM events WHERE project_id <> :a", a=a.id
    )
    assert n.n == 0  # nothing stored for B either

    b = _bearer(B_READ_KEY)
    calls = [
        ("GET", "investigation", None),
        ("POST", "analysis", None),
        ("POST", "tests", _approve(DEBIT)),
    ]
    for verb, leaf, body in calls:
        url = "/api/v1/incidents/{}/" + leaf
        unknown = env.client.request(verb, url.format(UNKNOWN), json=body, headers=b)
        foreign = env.client.request(verb, url.format(a_iid), json=body, headers=b)
        assert unknown.status_code == foreign.status_code == 404
        assert foreign.json() == unknown.json()
    assert _a_rows(env, a.id) == before
