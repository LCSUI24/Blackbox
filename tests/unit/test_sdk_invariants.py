import ast
import copy
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from blackbox import (
    BlackBoxMiddleware,
    ConfigurationError,
    capture_state,
    get_drop_count,
    hooks,
    init,
    invariants,
)
from blackbox import config as sdk_config
from blackbox.context import reset_trace, set_trace
from blackbox.invariants import MAX_INT, evaluate
from fastapi import FastAPI
from fastapi.testclient import TestClient

KEY = "bbk_test_0000000000000000000000000000000000000000000"
SAFE = {"inventory": {"stock": "int", "name": "str"}}
STOCK_RULE: dict[str, Any] = {
    "id": "stock_non_negative",
    "operation": "inventory",
    "expect": {"op": ">=", "left": "post.stock", "right": 0},
}
PLANTED_NUMBER = 987654321
BOOM = RuntimeError("app failure")  # module-level so identity can be asserted


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(sdk_config, "_sdk", None)
    yield


def _init(rules: list[Any], safe_fields: dict[str, Any] = SAFE) -> Any:
    return init(
        "https://c.example",
        KEY,
        safe_fields=safe_fields,
        invariants=rules,
        start_sender=False,
    )


def _rule(**changes: Any) -> dict[str, Any]:
    rule = copy.deepcopy(STOCK_RULE)
    rule.update(changes)
    return rule


def _expect(left: Any = "post.stock", right: Any = 0, op: str = ">=") -> Any:
    return {"op": op, "left": left, "right": right}


def _nest(depth: int) -> Any:
    expr: Any = 1
    for _ in range(depth - 1):
        expr = {"add": [expr, 1]}
    return expr


# --- inventory rule post.stock >= 0 (9.1) ---


@pytest.mark.parametrize(
    ("snapshot", "result", "actual", "missing"),
    [
        ({"pre": {}, "post": {"stock": 3}}, "PASS", 3, []),
        ({"pre": {}, "post": {"stock": -1}}, "VIOLATED", -1, []),
        ({"pre": {}, "post": {}}, "INSUFFICIENT_EVIDENCE", None, ["post.stock"]),
    ],
)
def test_inventory_rule_results(
    snapshot: dict[str, Any], result: str, actual: int | None, missing: list[str]
) -> None:
    sdk = _init([STOCK_RULE])
    (rule,) = sdk.config.invariants["inventory"]
    assert evaluate(rule, snapshot) == {
        "invariant_id": "stock_non_negative",
        "result": result,
        "expected": 0,
        "actual": actual,
        "missing": missing,
    }


def test_rules_stored_per_operation_and_deep_copied() -> None:
    given = _rule()
    sdk = _init([given])
    given["expect"]["right"] = 5
    assert sdk.config.invariants == {"inventory": (STOCK_RULE,)}


def test_no_invariants_defaults_empty() -> None:
    assert _init([]).config.invariants == {}
    sdk = init("https://c.example", KEY, start_sender=False)
    assert sdk.config.invariants == {}


# --- one ConfigurationError per 1.2 case ---

CASES: list[tuple[str, list[Any], str, list[str]]] = [
    ("unknown key", [_rule(**{"SEEDED-SECRET-1": "x"})], "[stock_non_negative]", []),
    (
        "unknown op",
        [_rule(expect=_expect(op="SEEDED-SECRET-2"))],
        "[stock_non_negative].expect.op",
        [],
    ),
    (
        "bool literal",
        [_rule(expect=_expect(right=True))],
        "[stock_non_negative].expect.right",
        ["True"],
    ),
    (
        "float literal",
        [_rule(expect=_expect(right=987654.5))],
        "[stock_non_negative].expect.right",
        ["987654.5"],
    ),
    (
        "string literal",
        [_rule(expect=_expect(right="SEEDED-SECRET-3"))],
        "[stock_non_negative].expect.right",
        [],
    ),
    (
        "literal 2**53",
        [_rule(expect=_expect(right=2**53))],
        "[stock_non_negative].expect.right",
        [str(2**53)],
    ),
    (
        "malformed ref",
        [_rule(expect=_expect(left="other.SEEDED_SECRET_4"))],
        "[stock_non_negative].expect.left",
        [],
    ),
    (
        "non-int field",
        [_rule(expect=_expect(left="post.name"))],
        "[stock_non_negative].expect.left",
        ["post.name"],
    ),
    (
        "undeclared field",
        [_rule(expect=_expect(left="post.SEEDED_SECRET_5"))],
        "[stock_non_negative].expect.left",
        [],
    ),
    (
        "depth 5",
        [_rule(expect=_expect(right=_nest(5)))],
        "[stock_non_negative].expect.right.add[0].add[0].add[0].add[0]",
        [],
    ),
    ("duplicate id", [_rule(), _rule()], "[stock_non_negative].id", []),
    (
        "undeclared operation",
        [_rule(operation="SEEDED_SECRET_6")],
        "[stock_non_negative].operation",
        [],
    ),
    ("33 rules", [_rule(id=f"r{i}") for i in range(33)], "invariants:", []),
    (
        "9 when",
        [_rule(when=[_expect(right=PLANTED_NUMBER)] * 9)],
        "[stock_non_negative].when",
        [],
    ),
    ("bad id", [_rule(id="SEEDED-SECRET-7")], "invariants[0].id", []),
]


@pytest.mark.parametrize(
    ("rules", "fragment", "planted"),
    [c[1:] for c in CASES],
    ids=[c[0] for c in CASES],
)
def test_invalid_rule_raises_without_values(
    rules: list[Any], fragment: str, planted: list[str]
) -> None:
    with pytest.raises(ConfigurationError) as info:
        _init(rules)
    msg = str(info.value)
    assert fragment in msg
    for value in ["SEEDED", str(PLANTED_NUMBER), *planted]:
        assert value not in msg
    assert info.value.__cause__ is None and info.value.__suppress_context__
    assert sdk_config.get_sdk() is None


def test_limits_accepted_at_boundary() -> None:
    _init([_rule(id=f"r{i}") for i in range(32)])
    _init([_rule(when=[_expect()] * 8)])
    _init([_rule(expect=_expect(right=_nest(4)))])
    _init([_rule(expect=_expect(right=MAX_INT))])
    _init([_rule(expect=_expect(right=-MAX_INT))])


# --- no dynamic execution (1.3) ---


def test_interpreter_uses_no_dynamic_execution() -> None:
    tree = ast.parse(Path(invariants.__file__).read_text(encoding="utf-8"))
    banned = {"eval", "exec", "compile", "getattr", "__import__", "importlib"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):  # builtins; re.compile is an attribute
            assert node.id not in banned
        elif isinstance(node, ast.Import):
            assert all(a.name.split(".")[0] not in banned for a in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert (node.module or "").split(".")[0] not in banned


# --- out-of-range evidence (2.2, 2.7) ---


def test_field_beyond_max_int_is_insufficient() -> None:
    (rule,) = _init([STOCK_RULE]).config.invariants["inventory"]
    r = evaluate(rule, {"pre": {}, "post": {"stock": 2**53}})
    assert r is not None
    assert r["result"] == "INSUFFICIENT_EVIDENCE"
    assert r["missing"] == ["post.stock"]


def test_add_overflow_is_insufficient() -> None:
    rule_in = _rule(
        expect=_expect(left="post.stock", right={"add": ["pre.stock", "pre.stock"]})
    )
    (rule,) = _init([rule_in]).config.invariants["inventory"]
    r = evaluate(rule, {"pre": {"stock": MAX_INT}, "post": {"stock": 0}})
    assert r == {
        "invariant_id": "stock_non_negative",
        "result": "INSUFFICIENT_EVIDENCE",
        "expected": None,
        "actual": 0,
        "missing": [],
    }


def test_when_false_wins_and_unknown_when_is_insufficient() -> None:
    when_false = _rule(when=[_expect(left="pre.stock", right=1)])
    (rule,) = _init([when_false]).config.invariants["inventory"]
    assert evaluate(rule, {"pre": {"stock": 0}, "post": {}}) is None
    r = evaluate(rule, {"pre": {}, "post": {"stock": -1}})
    assert r is not None and r["result"] == "INSUFFICIENT_EVIDENCE"
    assert r["missing"] == ["pre.stock"]


def test_non_dict_snapshot_roots_are_empty() -> None:
    (rule,) = _init([STOCK_RULE]).config.invariants["inventory"]
    r = evaluate(rule, {"pre": [1], "post": "x"})
    assert r is not None and r["result"] == "INSUFFICIENT_EVIDENCE"


# --- capture_state wiring (1.4, 1.5, 2.1, 2.5) ---

TRACE = UUID("00000000-0000-0000-0000-0000000000aa")
WIRED_SAFE = {
    "inventory": {"stock": "int", "name": "str", "api_key": "str"},
    "inventory.input": {"qty": "int", "token": "str"},
}
QTY_RULE: dict[str, Any] = {
    "id": "stock_covers_qty",
    "operation": "inventory",
    "expect": {"op": ">=", "left": "pre.stock", "right": "input.qty"},
}


@pytest.fixture
def trace() -> Iterator[None]:
    token = set_trace(TRACE)
    yield
    reset_trace(token)


def _wired(rules: list[Any], cap: int = 100) -> Any:
    return init(
        "https://c.example",
        KEY,
        safe_fields=WIRED_SAFE,
        invariants=rules,
        queue_capacity=cap,
        start_sender=False,
    )


def test_capture_state_inventory_end_to_end(trace: None) -> None:
    sdk = _wired([STOCK_RULE])
    ids = [
        capture_state("inventory", {"stock": 5}, {"stock": s})
        for s in (3, -1, "x")  # PASS, VIOLATED, INSUFFICIENT_EVIDENCE
    ]
    events = sdk.queue.drain()
    snaps, results = events[0::2], events[1::2]
    assert [s["type"] for s in snaps] == ["state_snapshot"] * 3
    assert [s["event_id"] for s in snaps] == [str(i) for i in ids]
    assert all("input" not in s["safe_payload"] for s in snaps)
    assert [r["type"] for r in results] == ["domain_event"] * 3
    assert [r["operation"] for r in results] == [
        "invariant_check",
        "invariant_violation",
        "invariant_check",
    ]
    assert [r["safe_payload"]["result"] for r in results] == [
        "PASS",
        "VIOLATED",
        "INSUFFICIENT_EVIDENCE",
    ]
    assert [r["safe_payload"]["actual"] for r in results] == [3, -1, None]
    assert results[2]["safe_payload"]["missing"] == ["post.stock"]
    assert [r["parent_event_id"] for r in results] == [str(i) for i in ids]
    assert all(r["missing_fields"] is None for r in results)
    assert [e["sequence"] for e in events] == list(range(1, 7))
    assert get_drop_count() == 0


def test_inputs_filtered_redacted_and_evaluated(trace: None) -> None:
    sdk = _wired([QTY_RULE])
    capture_state(
        "inventory",
        {"stock": 5},
        {"stock": 3},
        inputs={"qty": 2, "token": "SEEDED-SECRET-1", "extra": "SEEDED-SECRET-2"},
    )
    snap, result = sdk.queue.drain()
    assert snap["safe_payload"]["input"] == {"qty": 2}
    assert snap["missing_fields"] == [
        "pre.name",
        "pre.api_key",
        "post.name",
        "post.api_key",
    ]
    assert result["safe_payload"]["result"] == "PASS"
    assert "SEEDED" not in json.dumps([snap, result])
    capture_state("inventory", {"stock": 5}, {"stock": 3}, inputs={"qty": True})
    snap, result = sdk.queue.drain()
    assert snap["safe_payload"]["input"] == {}
    assert "input.qty" in snap["missing_fields"]
    assert result["safe_payload"]["missing"] == ["input.qty"]


def test_no_input_schema_gives_empty_input(trace: None) -> None:
    sdk = init(
        "https://c.example",
        KEY,
        safe_fields={"inventory": {"stock": "int"}},
        start_sender=False,
    )
    capture_state("inventory", {"stock": 1}, {"stock": 1}, inputs={"qty": 2})
    (snap,) = sdk.queue.drain()
    assert snap["safe_payload"] == {
        "pre": {"stock": 1},
        "post": {"stock": 1},
        "input": {},
    }
    assert snap["missing_fields"] == []


def test_dropped_snapshot_emits_no_result(trace: None) -> None:
    sdk = _wired([STOCK_RULE], cap=1)
    assert sdk.queue.enqueue({"filler": True})
    assert capture_state("inventory", {"stock": 1}, {"stock": -1}) is None
    assert sdk.queue.drain() == [{"filler": True}]
    assert get_drop_count() == 1  # only the snapshot; no orphan result attempted


def _app(pre: Any, post: Any, inputs: Any, raises: bool) -> FastAPI:
    app = FastAPI()

    @app.post("/op")
    def op() -> dict[str, int]:
        capture_state("inventory", pre, post, inputs=inputs)
        if raises:
            raise BOOM
        return {"ok": 1}

    app.add_middleware(BlackBoxMiddleware)
    return app


def _call(app: FastAPI) -> tuple[int, bytes] | BaseException:
    try:
        r = TestClient(app).post("/op")
    except RuntimeError as e:
        return e
    return r.status_code, r.content


DEEP: Any = 1
for _ in range(40):
    DEEP = {"stock": DEEP}
MALFORMED = {
    "huge ints": ({"stock": 10**100}, {"stock": -(10**100)}, {"qty": 2**64}),
    "deep nesting": (DEEP, {"stock": [DEEP]}, {"qty": DEEP}),
    "non-dict pre": (None, {"stock": 1}, None),
    "non-dict post": ({"stock": 1}, [1, 2], None),
    "non-dict inputs": ({"stock": 1}, {"stock": 1}, "x"),
    "list inputs": ({"stock": 1}, {"stock": 1}, [("qty", 1)]),
}


@pytest.mark.parametrize("raises", [False, True], ids=["return", "raise"])
@pytest.mark.parametrize(
    ("pre", "post", "inputs"), list(MALFORMED.values()), ids=list(MALFORMED)
)
def test_malformed_data_never_changes_app_call(
    pre: Any, post: Any, inputs: Any, raises: bool
) -> None:
    baseline = _call(_app(pre, post, inputs, raises))  # no SDK installed
    sdk = _wired([STOCK_RULE, QTY_RULE])
    assert _call(_app(pre, post, inputs, raises)) == baseline
    if raises:
        assert baseline is BOOM
    results = [
        e["safe_payload"]["result"]
        for e in sdk.queue.drain()
        if e["operation"] in ("invariant_check", "invariant_violation")
    ]
    assert set(results) <= {"INSUFFICIENT_EVIDENCE"}


def test_raising_evaluate_counts_drop_and_keeps_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app = _app({"stock": 1}, {"stock": -1}, {"qty": 1}, raises=False)
    baseline = TestClient(app).post("/op")
    sdk = _wired([STOCK_RULE, QTY_RULE])

    def boom(*_: Any) -> Any:
        raise RuntimeError("SEEDED-SECRET-9")

    monkeypatch.setattr(hooks, "evaluate", boom)
    r = TestClient(app).post("/op")
    assert (r.status_code, r.headers.items(), r.content) == (
        baseline.status_code,
        baseline.headers.items(),
        baseline.content,
    )
    events = sdk.queue.drain()
    assert [e["type"] for e in events] == [
        "request_start",
        "state_snapshot",
        "request_end",
    ]
    assert get_drop_count() == 2  # one per rule


def test_planted_forbidden_keys_absent_everywhere(trace: None) -> None:
    sdk = _wired([STOCK_RULE, QTY_RULE])
    capture_state(
        "inventory",
        {"stock": 1, "api_key": "SEEDED-SECRET-1"},
        {"stock": -1, "api_key": "SEEDED-SECRET-2", "password": "SEEDED-SECRET-3"},
        inputs={"qty": 5, "token": "SEEDED-SECRET-4"},
    )
    events = sdk.queue.drain()
    assert [e["operation"] for e in events] == ["inventory"] + [
        "invariant_violation"
    ] * 2
    dumped = json.dumps(events)
    assert "SEEDED" not in dumped
    assert "api_key" not in dumped and "token" not in dumped
