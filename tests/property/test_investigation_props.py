"""Property tests for the incident-to-verification spec."""

import asyncio
import json
import subprocess  # noqa: S404  # only CompletedProcess for the stub
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest import mock
from uuid import UUID

import httpx
import pytest
import replay
from api import analysis
from api import checkout_v1 as c
from api.analysis import (
    MAX_RESPONSE_BYTES,
    accept_model_output,
    derive_fixture,
    rule_fallback,
)
from api.main import create_app
from fastapi.testclient import TestClient
from hypothesis import HealthCheck, event, given, settings
from hypothesis import strategies as st
from sqlalchemy import text

from tests._db import truncate_all
from tests.integration.conftest import FixedClock

json_values = st.recursive(
    st.none() | st.booleans() | st.integers() | st.floats() | st.text(),
    lambda inner: st.lists(inner) | st.dictionaries(st.text(), inner),
    max_leaves=10,
)
# Near-valid values (in-range ints, edges, int-like strings) so many examples render.
slot_values = (
    st.integers(-1, 10**9 + 1)
    | st.sampled_from([0, 1, 100, 101, 10**9, True, False, 1.0, "1", "1\nimport os"])
    | json_values
)
fixtures = (
    json_values
    | st.fixed_dictionaries(
        {k: slot_values for k in c.LIMITS}, optional={"extra": json_values}
    )
    | st.fixed_dictionaries({k: st.integers(*lim) for k, lim in c.LIMITS.items()})
)
SLOT_LINES = {
    "INITIAL_BALANCE = $initial_balance": "initial_balance",
    "AMOUNT = $amount": "amount",
    "INITIAL_ORDERS = $initial_orders": "initial_orders",
}


# Feature: incident-to-verification, Property 3: CP-3 Integers Only
@given(fixtures)
def test_prop_template_integers_only(raw: Any) -> None:
    """prop_template_integers_only. **Validates: Requirements 2.4, 2.5**"""
    fx = c.validate_fixture(raw)
    event("rendered" if fx else "rejected")
    if fx is None:
        return
    _assert_integer_slots(fx)
    assert all(raw[k] == fx[k] for k in c.LIMITS)


def _assert_integer_slots(fx: dict[str, int]) -> None:
    """Rendered code differs from TEMPLATE only at the three in-range int slots."""
    template = c.TEMPLATE.template.splitlines()
    code = c.render(fx).splitlines()
    assert len(code) == len(template)
    for t, r in zip(template, code, strict=True):
        name = SLOT_LINES.get(t)
        if name is None:
            assert r == t
            continue
        lo, hi = c.LIMITS[name]
        value = r.removeprefix(t.split("$")[0])
        assert value == str(int(value)) and lo <= int(value) <= hi
        assert int(value) == fx[name]


snapshot_sides = (
    st.fixed_dictionaries(
        {}, optional={"balance": slot_values, "order_count": slot_values}
    )
    | json_values
)
snapshot_payloads = (
    st.fixed_dictionaries({}, optional={"pre": snapshot_sides, "post": snapshot_sides})
    | json_values
)
statuses = st.sampled_from([200, 499, 500, 503, 599, 600, "500", 500.0, None])


def _side(balance: st.SearchStrategy[int]) -> st.SearchStrategy[dict[str, int]]:
    return st.fixed_dictionaries(
        {"balance": balance, "order_count": st.integers(0, 100)}
    )


# Every Req 2.4 condition met except, half the time, post.balance < pre.balance.
valid_scenario = st.tuples(
    st.fixed_dictionaries(
        {"pre": _side(st.integers(1, 10**9)), "post": _side(st.integers(0, 10**9))}
    ),
    st.sampled_from([500, 503, 599]),
)


@st.composite
def incident_events(draw: st.DrawFn) -> tuple[list[Any], str]:
    """Snapshot(s) with arbitrary payloads, a Request_End and a completeness."""
    if draw(st.booleans()):
        payload, status = draw(valid_scenario)
        evs = [
            SimpleNamespace(
                event_id=UUID(int=10),
                sequence=2,
                type="state_snapshot",
                operation="checkout",
                safe_payload=payload,
            ),
            SimpleNamespace(
                event_id=UUID(int=99),
                sequence=10,
                type="request_end",
                operation="http",
                safe_payload={"route": "/checkout", "status_code": status},
            ),
        ]
        return evs, "complete"
    evs = []
    for i in range(draw(st.sampled_from([1, 1, 1, 0, 2]))):
        evs.append(
            SimpleNamespace(
                event_id=UUID(int=10 + i),
                sequence=2 + i,
                type="state_snapshot",
                operation=draw(st.sampled_from(["checkout", "checkout", "other"])),
                safe_payload=draw(snapshot_payloads),
            )
        )
    if draw(st.integers(0, 9)):
        route = draw(st.sampled_from(["/checkout", "/checkout", "/other"]))
        status = draw(statuses)
        evs.append(
            SimpleNamespace(
                event_id=UUID(int=99),
                sequence=10,
                type="request_end",
                operation="http",
                safe_payload={"route": route, "status_code": status},
            )
        )
    return evs, draw(st.sampled_from(["complete", "complete", "incomplete"]))


# Feature: incident-to-verification, Property 3: CP-3 Integers Only
@given(incident_events())
def test_prop_template_integers_only_via_derive_fixture(
    drawn: tuple[list[Any], str],
) -> None:
    """prop_template_integers_only through derive_fixture.
    **Validates: Requirements 2.3, 2.4, 2.5**"""
    evs, completeness = drawn
    fx = derive_fixture(evs, completeness)
    event("rendered" if fx else "rejected")
    if fx is None:
        return
    _assert_integer_slots(fx)
    # Accepted only with the Req 2.4 evidence, and amount = pre - post (Req 2.3).
    (snap,) = [
        e for e in evs if e.type == "state_snapshot" and e.operation == "checkout"
    ]
    (end,) = [e for e in evs if e.type == "request_end"]
    pre, post = snap.safe_payload["pre"], snap.safe_payload["post"]
    assert completeness == "complete" and end.safe_payload["route"] == "/checkout"
    assert type(end.safe_payload["status_code"]) is int
    assert end.safe_payload["status_code"] >= 500
    assert type(post["balance"]) is int and type(post["order_count"]) is int
    assert 0 <= post["order_count"] <= 100
    assert fx == {
        "initial_balance": pre["balance"],
        "amount": pre["balance"] - post["balance"],
        "initial_orders": pre["order_count"],
    }


DEBIT_MUTATIONS = (
    "none",
    "drop_snapshot",
    "drop_result",
    "drop_end",
    "drop_field",
    "non_int_field",
    "conflict",
    "reparent",
    "perturb_expected",
    "perturb_actual",
)
DEBIT_FIELDS = (
    ("pre", "balance"),
    ("pre", "order_count"),
    ("post", "balance"),
    ("post", "order_count"),
    ("input", "amount"),
)


def _debit_events(
    pre_b: int, pre_o: int, post_b: int, amount: int
) -> list[SimpleNamespace]:
    """A buggy double-charge trace in the demo's event shapes."""
    snap_id, res_id = UUID(int=10), UUID(int=11)
    payload = {
        "pre": {"balance": pre_b, "order_count": pre_o},
        "post": {"balance": post_b, "order_count": pre_o + 1},
        "input": {"amount": amount},
    }
    result = {
        "invariant_id": c.DEBIT_INVARIANT,
        "result": "VIOLATED",
        "expected": pre_b - amount,
        "actual": post_b,
        "missing": [],
    }
    end = {"method": "POST", "route": "/checkout", "status_code": 200}
    rows = [
        (snap_id, 2, "state_snapshot", "checkout", payload, None),
        (res_id, 3, "domain_event", "invariant_violation", result, snap_id),
        (UUID(int=99), 4, "request_end", "http", end, None),
    ]
    return [
        SimpleNamespace(
            event_id=i,
            sequence=s,
            type=t,
            operation=o,
            safe_payload=p,
            parent_event_id=parent,
        )
        for i, s, t, o, p, parent in rows
    ]


# Feature: business-invariant-engine, Property 5: CP-5 Amount comes from inputs
@given(
    st.integers(*c.LIMITS["initial_balance"]),
    st.integers(*c.LIMITS["initial_orders"]),
    st.integers(-(2**40), 2**40),
    st.integers(-(2**40), 2**40),
    st.data(),
)
def test_prop_amount_from_input(
    pre_b: int, pre_o: int, post_b: int, other_post_b: int, data: st.DataObject
) -> None:
    """prop_amount_from_input. **Validates: Requirements 5.1, 5.2, 5.3**"""
    amount = data.draw(st.integers(c.LIMITS["amount"][0], pre_b))
    mutation = data.draw(st.sampled_from(DEBIT_MUTATIONS))
    event(mutation)
    evs = _debit_events(pre_b, pre_o, post_b, amount)
    snap, res, end = evs
    if mutation == "none":
        fx = derive_fixture(evs, "complete", c.DEBIT_INVARIANT)
        assert fx == {
            "initial_balance": pre_b,
            "amount": amount,
            "initial_orders": pre_o,
        }
        # Another recorded post.balance never changes the amount.
        other = _debit_events(pre_b, pre_o, other_post_b, amount)
        assert derive_fixture(other, "complete", c.DEBIT_INVARIANT) == fx
        return
    if mutation.startswith("drop_") and mutation != "drop_field":
        evs.remove({"snapshot": snap, "result": res, "end": end}[mutation[5:]])
    elif mutation in ("drop_field", "non_int_field"):
        side, field = data.draw(st.sampled_from(DEBIT_FIELDS))
        if mutation == "drop_field":
            del snap.safe_payload[side][field]
        else:
            v = snap.safe_payload[side][field]
            snap.safe_payload[side][field] = data.draw(
                st.sampled_from([str(v), float(v), True, None, [v]])
            )
    elif mutation == "conflict":
        second = SimpleNamespace(**vars(res))
        second.event_id = UUID(int=12)
        second.safe_payload = {
            **res.safe_payload,
            "actual": data.draw(st.integers(-(2**40), 2**40)),
        }
        evs.append(second)
    elif mutation == "reparent":
        res.parent_event_id = data.draw(
            st.sampled_from([None, UUID(int=77), end.event_id])
        )
    else:
        key = mutation.removeprefix("perturb_")
        delta = data.draw(st.integers(-(2**20), 2**20).filter(bool))
        res.safe_payload[key] += delta
    assert derive_fixture(evs, "complete", c.DEBIT_INVARIANT) is None


HEX_A, HEX_B = "a" * 64, "b" * 64
hexes = st.sampled_from([HEX_A, HEX_B, "A" * 64, "a" * 63, ""]) | json_values
# (summary line, known counts) so the oracle need not parse output itself.
SUMMARIES = [
    ("1 failed in 0.10s", {"failed": 1}),
    ("1 passed in 0.10s", {"passed": 1}),
    ("1 passed, 2 warnings in 0.10s", {"passed": 1}),
    ("1 failed, 1 passed in 0.10s", {"failed": 1, "passed": 1}),
    ("2 failed in 0.10s", {"failed": 2}),
    ("1 error in 0.10s", {"error": 1}),
    ("no tests ran in 0.10s", {}),
]
outputs = st.one_of(
    st.tuples(st.text(max_size=40), st.sampled_from(SUMMARIES)).map(
        lambda t: (f"{t[0]}\n{t[1][0]}\n", t[1][1])
    ),
    st.sampled_from(SUMMARIES[:2]),  # bare summary lines, the common real case
    json_values.map(lambda o: (o, None)),  # None: counts unknown to the oracle
)
fingerprints = (
    st.fixed_dictionaries({"buggy": hexes, "fixed": hexes}, optional={"x": hexes})
    | json_values
)
run_fields = {
    "status": st.sampled_from(["ran", "timeout", "hash_mismatch", "invalid_job"])
    | json_values,
    "variant": st.sampled_from(["buggy", "fixed", "other"]) | json_values,
    "code_sha256": fingerprints,
    "exit_code": st.sampled_from([0, 1, 2, True, 1.0]) | json_values,
    "test_hash": hexes,
    "fixture_hash": hexes,
    "failing_line": st.sampled_from([c.BALANCE_LINE, c.DEBIT_LINE, "assert x"])
    | json_values,
}


@st.composite
def run_results(draw: st.DrawFn) -> tuple[Any, dict[str, int] | None, str]:
    """(Run_Result, counts known to the oracle, requested variant)."""
    variant = draw(st.sampled_from(c.VARIANTS))
    if draw(st.integers(0, 9)) == 0:
        return draw(json_values), None, variant  # None, lists, scalars, any dict
    out, counts = draw(outputs)
    # Start from a well-formed run so FAIL_EXPECTED/PASS are reachable, then
    # replace, drop or add fields.
    r: dict[str, Any] = {
        "status": "ran",
        "variant": variant,
        "code_sha256": {"buggy": HEX_A, "fixed": HEX_B},
        "exit_code": int(bool(counts and "failed" in counts)),
        "test_hash": HEX_A,
        "fixture_hash": HEX_B,
        "failing_line": draw(st.sampled_from(sorted(c.EXPECTED_LINES.values()))),
        "output": out,
    }
    for k in draw(st.sets(st.sampled_from(sorted(run_fields)), max_size=3)):
        if draw(st.booleans()):
            r[k] = draw(run_fields[k])
        else:
            del r[k]
    if draw(st.booleans()):
        r.update(draw(st.dictionaries(st.text(max_size=5), json_values, max_size=2)))
    return r, counts, variant


def _fingerprinted(r: dict[str, Any]) -> bool:
    fp = r.get("code_sha256")
    return (
        isinstance(fp, dict)
        and set(fp) == {"buggy", "fixed"}
        and all(
            isinstance(v, str) and len(v) == 64 and set(v) <= set("0123456789abcdef")
            for v in fp.values()
        )
    )


# Feature: incident-to-verification, Property 4: CP-4 Classification Totality
# Feature: business-invariant-engine, Property 6: CP-6 VERIFIED gate with fingerprints
@given(run_results(), st.sampled_from(sorted(c.TEMPLATES)))
def test_prop_outcome_total(
    drawn: tuple[Any, dict[str, int] | None, str], invariant: str
) -> None:
    """prop_outcome_total. **Validates: Requirements 4.2, 4.6, 6.2**"""
    r, counts, variant = drawn
    # Artifact hashes fixed; the generator mutates the reported ones.
    outcome = c.classify(r, variant, HEX_A, HEX_B, invariant)
    event(outcome)
    assert outcome in ("FAIL_EXPECTED", "PASS", "INCONCLUSIVE")
    if outcome == "INCONCLUSIVE":
        return
    # Req 4.2 preconditions shared by both non-INCONCLUSIVE outcomes.
    assert isinstance(r, dict) and r.get("variant") == variant and _fingerprinted(r)
    if outcome == "FAIL_EXPECTED":
        assert r["exit_code"] == 1 and type(r["exit_code"]) is int
        assert r.get("failing_line") == c.EXPECTED_LINES[invariant]
        assert counts in (None, {"failed": 1})
    else:
        assert r["exit_code"] == 0 and type(r["exit_code"]) is int
        assert counts in (None, {"passed": 1})
    assert counts is not None or isinstance(r["output"], str)


OUTCOMES = ("FAIL_EXPECTED", "PASS", "INCONCLUSIVE")
reported_fields = {
    "variant": st.sampled_from(["buggy", "fixed", "other"]) | json_values,
    "test_hash": hexes,
    "fixture_hash": hexes,
    "code_sha256": fingerprints,
}
CODE = {"buggy": HEX_A, "fixed": HEX_B}


@st.composite
def reported(draw: st.DrawFn, variant: str) -> Any:
    """A matching report for `variant`, then swapped, random or missing fields."""
    if draw(st.integers(0, 9)) == 0:
        return draw(json_values)  # non-dict results
    r: dict[str, Any] = {
        "variant": variant,
        "test_hash": HEX_A,
        "fixture_hash": HEX_B,
        "code_sha256": dict(CODE),  # shared by both runs unless mutated below
    }
    if draw(st.integers(0, 3)) == 0:
        r["test_hash"], r["fixture_hash"] = HEX_B, HEX_A  # swapped
    if draw(st.integers(0, 3)) == 0:  # well-formed but different fingerprint
        r["code_sha256"] = {**CODE, draw(st.sampled_from(c.VARIANTS)): "c" * 64}
    for k in draw(st.sets(st.sampled_from(sorted(reported_fields)), max_size=2)):
        if draw(st.booleans()):
            r[k] = draw(reported_fields[k])
        else:
            del r[k]
    return r


# Feature: incident-to-verification, Property 5: CP-5 VERIFIED Gate
# Feature: business-invariant-engine, Property 6: CP-6 VERIFIED gate with fingerprints
@given(
    # Bias toward the gate pair so VERIFIED is reached; all 9 pairs still drawn.
    st.just(("FAIL_EXPECTED", "PASS"))
    | st.tuples(st.sampled_from(OUTCOMES), st.sampled_from(OUTCOMES)),
    reported("buggy"),
    reported("fixed"),
)
def test_prop_verified_requires_match(
    outcomes: tuple[str, str], rb: Any, rf: Any
) -> None:
    """prop_verified_requires_match. **Validates: Requirements 4.3, 6.3**"""
    b, f = outcomes
    v = c.verdict(b, f, rb, rf, HEX_A, HEX_B)
    event(v)

    def matches(r: Any, variant: str) -> bool:
        return (
            isinstance(r, dict)
            and r.get("variant") == variant
            and r.get("test_hash") == HEX_A
            and r.get("fixture_hash") == HEX_B
            and _fingerprinted(r)
        )

    if "INCONCLUSIVE" in (b, f):
        assert v == "INCONCLUSIVE"
    elif (
        (b, f) == ("FAIL_EXPECTED", "PASS")
        and matches(rb, "buggy")
        and matches(rf, "fixed")
        and rb["code_sha256"] == rf["code_sha256"]
    ):
        assert v == "VERIFIED"
    else:
        assert v == "NOT_VERIFIED"


@st.composite
def valid_fixtures(draw: st.DrawFn) -> dict[str, int]:
    balance = draw(st.integers(*c.LIMITS["initial_balance"]))
    return {
        "initial_balance": balance,
        "amount": draw(st.integers(c.LIMITS["amount"][0], balance)),
        "initial_orders": draw(st.integers(*c.LIMITS["initial_orders"])),
    }


def _stub_run(argv: list[str], **_: Any) -> subprocess.CompletedProcess[str]:
    return subprocess.CompletedProcess(argv, 0, "1 passed in 0.01s\n", "")


# Feature: incident-to-verification, Property 2: CP-2 Generator Determinism
@given(valid_fixtures(), st.sampled_from(c.VARIANTS))
def test_prop_generator_deterministic(fx: dict[str, int], variant: str) -> None:
    """prop_generator_deterministic. **Validates: Requirements 2.5, 2.6, 3.3**"""
    assert c.validate_fixture(fx) == fx
    code, fjson = c.render(fx).encode(), c.fixture_json(fx)
    assert c.render(dict(fx)).encode() == code
    assert c.fixture_json(dict(reversed(fx.items()))) == fjson
    th, fh = c.sha256(code), c.sha256(fjson)
    assert (c.sha256(c.render(fx).encode()), c.sha256(c.fixture_json(fx))) == (th, fh)
    job = {
        "adapter": "checkout_v1",
        "invariant": c.INVARIANT,
        "variant": variant,
        "fixture": fx,
        "test_hash": th,
        "fixture_hash": fh,
    }
    # Stub the pytest subprocess: CP-2 is about the sandbox re-render, not the run.
    with mock.patch.object(replay.subprocess, "run", _stub_run):
        r = replay.run_job(json.dumps(job).encode())
    assert r["status"] == "ran"
    assert (r["test_hash"], r["fixture_hash"]) == (th, fh)


@st.composite
def model_outputs(draw: st.DrawFn, ids: list[UUID]) -> tuple[Any, list[UUID] | None]:
    """(model content, cited ids if the content is well-formed Analysis JSON)."""
    if draw(st.integers(0, 4)) == 0:  # arbitrary JSON text or a non-string
        return draw(json_values.map(json.dumps) | json_values), None
    pool = st.sampled_from(ids) | st.uuids() if ids else st.uuids()
    cited = draw(st.lists(pool, max_size=4))
    content = {
        "root_cause": draw(st.text(min_size=1, max_size=20)),
        "evidence_event_ids": [str(i) for i in cited],
        "confidence": draw(st.sampled_from(["low", "medium", "high"])),
        "missing_context": draw(st.lists(st.text(max_size=10), max_size=2)),
        "suggested_fix": draw(st.text(max_size=20)),
    }
    texts = [
        content["root_cause"],
        content["suggested_fix"],
        *content["missing_context"],
    ]
    # NUL in any persisted text field makes the output malformed (not storable).
    return json.dumps(content), None if any("\x00" in t for t in texts) else cited


def _rule_condition(evs: list[Any]) -> bool:
    """Req 1.5, restated: one checkout snapshot, int post < pre, status >= 500."""
    snaps = [e for e in evs if e.type == "state_snapshot" and e.operation == "checkout"]
    ends = [e for e in evs if e.type == "request_end"]
    if len(snaps) != 1 or not ends:
        return False
    p = snaps[0].safe_payload
    pre = p.get("pre") if isinstance(p, dict) else None
    post = p.get("post") if isinstance(p, dict) else None
    if not isinstance(pre, dict) or not isinstance(post, dict):
        return False
    b0, b1 = pre.get("balance"), post.get("balance")
    s = max(ends, key=lambda e: e.sequence).safe_payload.get("status_code")
    return (
        type(b0) is int
        and type(b1) is int
        and b1 < b0
        and type(s) is int
        and 500 <= s <= 599
    )


# Feature: incident-to-verification, Property 1: CP-1 Evidence Subset
@given(incident_events(), st.data())
def test_prop_evidence_subset(
    drawn: tuple[list[Any], str], data: st.DataObject
) -> None:
    """prop_evidence_subset. **Validates: Requirements 1.3, 1.5, 1.6**"""
    evs, _ = drawn
    ids = {e.event_id for e in evs}
    content, cited = data.draw(model_outputs(sorted(ids)))
    result = accept_model_output(content, ids)
    event("llm accepted" if result else "llm rejected")
    if result is not None:
        assert result["source"] == "llm"
        assert set(result["evidence_event_ids"]) <= ids
    if cited is not None:
        # Well-formed output is rejected exactly when it cites an unknown id.
        assert (result is None) == (not set(cited) <= ids)

    rules = rule_fallback(evs)
    assert rules["source"] == "rules"
    assert set(rules["evidence_event_ids"]) <= ids
    if _rule_condition(evs):
        event("rules hypothesis")
        (snap,) = [
            e for e in evs if e.type == "state_snapshot" and e.operation == "checkout"
        ]
        end = max((e for e in evs if e.type == "request_end"), key=lambda e: e.sequence)
        assert rules["evidence_event_ids"] == [snap.event_id, end.event_id]
    else:
        assert rules["evidence_event_ids"] == []
        assert rules["confidence"] == "low"


LLM_URL = "https://llm.invalid/v1"
INGEST_KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
LLM_NOW = datetime(2026, 1, 1, 12, tzinfo=UTC)
LLM_EVENTS = [
    (1, "request_start", "POST", {}),
    (
        2,
        "state_snapshot",
        "checkout",
        {
            "pre": {"balance": 500_000, "order_count": 0},
            "post": {"balance": 350_000, "order_count": 0},
        },
    ),
    (
        3,
        "request_end",
        "POST /checkout",
        {"method": "POST", "route": "/checkout", "status_code": 500, "duration_ms": 3},
    ),
]
LLM_IDS = [UUID(int=0x7700 + n) for n, *_ in LLM_EVENTS]
# Behaviors the endpoint must handle before or around call_model (Req 1.4, 1.7, 1.11).
SKIPPED = ("unset_config", "quota_reached", "slot_busy")
CALLED = ("transport_error", "timeout", "non_2xx", "oversize", "reply")


@pytest.fixture(scope="module")
def llm_env(pg_url: str, pg_engine: Any) -> Iterator[Any]:
    """One app, project and buggy incident; the LLM only via MockTransport."""
    asyncio.run(truncate_all(pg_engine))
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BLACKBOX_DATABASE_URL", pg_url)
        mp.setenv("BLACKBOX_RETENTION_ENABLED", "false")
        mp.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "cp7")
        mp.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", INGEST_KEY)
        mp.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
        mp.setenv("BLACKBOX_LLM_BASE_URL", LLM_URL)
        mp.setenv("BLACKBOX_LLM_API_KEY", "SEEDED-SECRET-LLM-7")
        mp.setenv("BLACKBOX_LLM_MODEL", "test-model")
        with TestClient(create_app(clock=FixedClock(LLM_NOW))) as client:
            evs = [
                {
                    "event_id": str(eid),
                    "trace_id": str(UUID(int=0x77)),
                    "sequence": n,
                    "recorded_at": "2026-01-01T11:59:59+00:00",
                    "type": t,
                    "operation": op,
                    "safe_payload": p,
                }
                for eid, (n, t, op, p) in zip(LLM_IDS, LLM_EVENTS, strict=True)
            ]
            r = client.post(
                "/api/v1/events/batch",
                json={"events": evs},
                headers={"Authorization": "Bearer " + INGEST_KEY},
            )
            assert r.status_code == 202, r.text
            (iid,) = _sql(pg_engine, "SELECT id FROM incidents")
            yield client, pg_engine, iid[0]


def _sql(engine: Any, sql: str, **params: Any) -> Any:
    async def q() -> Any:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else None

    return asyncio.run(q())


def _reply_bytes(content: Any, pad: int = 0) -> bytes:
    body = {"choices": [{"message": {"content": content}}], "pad": " " * pad}
    return json.dumps(body).encode()  # allows NaN, which json.loads also reads


# Feature: incident-to-verification, Property 7: CP-7 Fallback Labeling
@settings(deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(st.sampled_from(SKIPPED + CALLED), st.data())
def test_prop_fallback_labeled(
    llm_env: Any, behavior: str, data: st.DataObject
) -> None:
    """prop_fallback_labeled. **Validates: Requirements 1.4, 1.7, 1.10, 1.11, 7.7**"""
    client, engine, iid = llm_env
    state = client.app.state
    event(behavior)
    _sql(engine, "DELETE FROM analyses")
    # A well-formed reply that would be accepted if the call were not skipped/failed.
    good = json.dumps(
        {
            "root_cause": "Hypothesis: debit before insert.",
            "evidence_event_ids": [str(LLM_IDS[1]), str(LLM_IDS[2])],
            "confidence": "medium",
            "missing_context": [],
            "suggested_fix": "One transaction.",
        }
    )
    content: Any = good
    if behavior == "reply":  # invalid JSON, schema violations, unknown ids, valid
        content, _ = data.draw(model_outputs(LLM_IDS))
    status = data.draw(st.sampled_from([400, 401, 429, 500, 503]))
    calls: list[httpx.Request] = []
    unexpected: list[httpx.Request] = []

    async def handler(req: httpx.Request) -> httpx.Response:
        if req.method != "POST" or str(req.url) != LLM_URL + "/chat/completions":
            unexpected.append(req)  # call_model swallows errors, so record and fail
            return httpx.Response(599)
        calls.append(req)
        if behavior == "transport_error":
            raise httpx.ConnectError("refused", request=req)
        if behavior == "timeout":
            await asyncio.sleep(5)
        if behavior == "non_2xx":
            return httpx.Response(status, content=_reply_bytes(good))
        if behavior == "oversize":  # accepted content, body just over 32 KiB
            return httpx.Response(200, content=_reply_bytes(good, MAX_RESPONSE_BYTES))
        return httpx.Response(200, content=_reply_bytes(content))

    settings_before, slot_before = state.settings, state.llm_slot
    state.llm_transport = httpx.MockTransport(handler)
    if behavior == "unset_config":
        field = data.draw(st.sampled_from(["llm_base_url", "llm_api_key", "llm_model"]))
        state.settings = settings_before.model_copy(update={field: None})
    if behavior == "slot_busy":
        state.llm_slot = asyncio.Semaphore(0)  # another call in flight
    if behavior == "quota_reached":
        _sql(
            engine,
            "INSERT INTO analyses (project_id, incident_id, root_cause, confidence, "
            "source, llm_attempted, created_at) SELECT project_id, id, 'r', 'low', "
            "'llm', true, CAST(:t AS timestamptz) - g * interval '1 minute' "
            "FROM incidents, "
            "generate_series(0, 49) AS g",
            t=LLM_NOW - timedelta(hours=23),
        )
    try:
        with mock.patch.object(analysis, "LLM_TIMEOUT_S", 0.05):
            r = client.post(
                f"/api/v1/incidents/{iid}/analysis",
                headers={"Authorization": "Bearer " + READ_KEY},
            )
    finally:
        state.settings, state.llm_slot = settings_before, slot_before
    assert r.status_code == 201, r.text
    body = r.json()
    assert unexpected == []
    assert len(calls) == (behavior in CALLED)
    assert body["llm_attempted"] is (behavior in CALLED)
    accepted = behavior == "reply" and (
        accept_model_output(content, set(LLM_IDS)) is not None
    )
    event(body["source"])
    assert body["source"] == ("llm" if accepted else "rules")
    if not accepted:
        assert {k: body[k] for k in RULE_FIELDS} == _rule_expected()
    (row,) = _sql(
        engine, "SELECT source FROM analyses WHERE id = :i", i=UUID(body["id"])
    )
    assert row.source == body["source"]


RULE_FIELDS = ("root_cause", "confidence", "source", "evidence_event_ids")


def _rule_expected() -> dict[str, Any]:
    evs = [
        SimpleNamespace(event_id=i, sequence=n, type=t, operation=op, safe_payload=p)
        for i, (n, t, op, p) in zip(LLM_IDS, LLM_EVENTS, strict=True)
    ]
    out = rule_fallback(evs)
    out["evidence_event_ids"] = [str(i) for i in out["evidence_event_ids"]]
    return {k: out[k] for k in RULE_FIELDS}
