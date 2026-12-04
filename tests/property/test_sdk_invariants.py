import re
from collections.abc import Iterator
from typing import Any
from uuid import UUID

import pytest
from blackbox import ConfigurationError, capture_state, init
from blackbox import config as sdk_config
from blackbox.context import reset_trace, set_trace
from blackbox.invariants import MAX_INT, evaluate, validate_rules
from blackbox.redaction import redact
from blackbox.schema import apply_schema
from hypothesis import assume, given
from hypothesis import strategies as st

KEY = "bbk_test_0000000000000000000000000000000000000000000"
SAFE = {
    "inv": {"a": "int", "b": "int", "c": "int", "s": "str"},
    "inv.input": {"x": "int", "y": "int"},
}
REFS = ["pre.a", "pre.b", "pre.c", "post.a", "post.b", "post.c", "input.x", "input.y"]
# independent of blackbox.invariants.OPS, so CP-2 is a real reference model
PY_OPS: dict[str, Any] = {
    "==": lambda a, b: a == b,
    "!=": lambda a, b: a != b,
    "<": lambda a, b: a < b,
    "<=": lambda a, b: a <= b,
    ">": lambda a, b: a > b,
    ">=": lambda a, b: a >= b,
}
RESULTS = {"PASS", "VIOLATED", "INSUFFICIENT_EVIDENCE"}
SMALL = 10**6


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(sdk_config, "_sdk", None)
    yield


def exprs(literals: st.SearchStrategy[int], depth: int = 1) -> Any:
    leaf = literals | st.sampled_from(REFS)
    if depth >= 4:
        return leaf
    sub = exprs(literals, depth + 1)
    node = st.builds(
        lambda k, a, b: {k: [a, b]}, st.sampled_from(["add", "sub"]), sub, sub
    )
    return leaf | node


def rules(literals: st.SearchStrategy[int], max_when: int = 3) -> Any:
    side = exprs(literals)
    cmp = st.fixed_dictionaries(
        {"op": st.sampled_from(list(PY_OPS)), "left": side, "right": side}
    )
    return st.fixed_dictionaries(
        {
            "id": st.from_regex(r"[a-z0-9_]{1,8}", fullmatch=True),
            "operation": st.just("inv"),
            "expect": cmp,
        },
        optional={"when": st.lists(cmp, max_size=max_when)},
    )


def _snap(values: st.SearchStrategy[Any]) -> Any:
    def part(names: str) -> Any:
        return st.fixed_dictionaries({}, optional={n: values for n in names})

    return st.fixed_dictionaries(
        {"pre": part("abc"), "post": part("abc"), "input": part("xy")}
    )


def _lookup(snap: dict[str, Any], ref: str) -> Any:
    root, _, name = ref.partition(".")
    return snap.get(root, {}).get(name)


def _safe(v: Any) -> bool:
    return type(v) is int and abs(v) <= MAX_INT


def _oracle(e: Any, snap: dict[str, Any], bad: set[str], over: list[bool]) -> Any:
    """Unbounded Python evaluation; records bad refs and add/sub overflows."""
    if type(e) is int:
        return e
    if isinstance(e, str):
        v = _lookup(snap, e)
        if _safe(v):
            return v
        bad.add(e)
        return None
    ((k, (a, b)),) = e.items()
    x, y = _oracle(a, snap, bad, over), _oracle(b, snap, bad, over)
    if x is None or y is None:
        return None
    r = x + y if k == "add" else x - y
    if abs(r) > MAX_INT:
        over.append(True)
        return None
    return r


bad_values = (
    st.booleans()
    | st.floats(allow_nan=False)
    | st.text(max_size=3)
    | st.just({"n": 1})
    | st.sampled_from([MAX_INT + 1, -(MAX_INT + 1), 2**64])
)
edge_ints = st.sampled_from([MAX_INT, -MAX_INT, MAX_INT // 2 + 1]) | st.integers(
    -SMALL, SMALL
)


# Feature: business-invariant-engine, Property 1: Missing evidence is never a violation
# **Validates: Requirements 2.2, 2.5, 2.7, 7.4**
@given(rule=rules(edge_ints), snap=_snap(edge_ints | bad_values))
def test_prop_missing_never_violated(
    rule: dict[str, Any], snap: dict[str, Any]
) -> None:
    (stored,) = validate_rules([rule], SAFE)["inv"]
    bad: set[str] = set()
    over: list[bool] = []
    for c in [*rule.get("when", []), rule["expect"]]:
        _oracle(c["left"], snap, bad, over)
        _oracle(c["right"], snap, bad, over)
    assume(bad or over)
    r = evaluate(stored, snap)
    assert r is None or r["result"] == "INSUFFICIENT_EVIDENCE"
    if r is not None:
        assert r["missing"] == sorted(bad)


def _value(e: Any, snap: dict[str, Any]) -> int:
    if type(e) is int:
        return e
    if isinstance(e, str):
        return int(_lookup(snap, e))
    ((k, (a, b)),) = e.items()
    x, y = _value(a, snap), _value(b, snap)
    return x + y if k == "add" else x - y


# Feature: business-invariant-engine, Property 2: Evaluation matches a reference model
# **Validates: Requirements 2.1, 2.3, 2.4, 2.6**
@given(
    rule=rules(st.integers(-SMALL, SMALL)),
    pre=st.fixed_dictionaries({n: st.integers(-SMALL, SMALL) for n in "abc"}),
    post=st.fixed_dictionaries({n: st.integers(-SMALL, SMALL) for n in "abc"}),
    inp=st.fixed_dictionaries({n: st.integers(-SMALL, SMALL) for n in "xy"}),
)
def test_prop_eval_model(
    rule: dict[str, Any],
    pre: dict[str, int],
    post: dict[str, int],
    inp: dict[str, int],
) -> None:
    snap = {"pre": pre, "post": post, "input": inp}
    (stored,) = validate_rules([rule], SAFE)["inv"]
    expected: dict[str, Any] | None
    if not all(
        PY_OPS[c["op"]](_value(c["left"], snap), _value(c["right"], snap))
        for c in rule.get("when", [])
    ):
        expected = None
    else:
        e = rule["expect"]
        actual, exp = _value(e["left"], snap), _value(e["right"], snap)
        expected = {
            "invariant_id": rule["id"],
            "result": "PASS" if PY_OPS[e["op"]](actual, exp) else "VIOLATED",
            "expected": exp,
            "actual": actual,
            "missing": [],
        }
    assert evaluate(stored, snap) == expected
    assert evaluate(stored, snap) == expected  # deterministic (2.6)


# --- CP-3 ---

planted_str = st.integers(0, 10**6).map(lambda n: f"SEEDED-SECRET-{n}")
planted_num = st.integers(10**9, 10**12) | st.integers(-(10**12), -(10**9))
words = st.sampled_from(
    ["id", "operation", "when", "expect", "op", "left", "right", "add", "sub", "inv"]
    + REFS
    + list(PY_OPS)
)
leaves = (
    st.none()
    | st.booleans()
    | st.floats(allow_nan=False)
    | st.integers(-5, 5)
    | planted_str
    | planted_num
    | words
)
json_like = st.recursive(
    leaves,
    lambda c: (
        st.lists(c, max_size=3)
        | st.dictionaries(words | planted_str | st.text(max_size=4), c, max_size=4)
    ),
    max_leaves=12,
)


@st.composite
def mutated_rule(draw: st.DrawFn) -> Any:
    rule: dict[str, Any] = dict(draw(rules(st.integers(-5, 5))))
    key = draw(st.sampled_from(["id", "operation", "when", "expect", "extra"]))
    rule[key if key != "extra" else draw(words | planted_str)] = draw(json_like)
    return rule


entries = rules(st.integers(-5, 5)) | mutated_rule() | json_like
rule_lists = st.lists(entries, max_size=3) | st.integers(30, 33).map(
    lambda n: [
        {
            "id": f"r{i}",
            "operation": "inv",
            "expect": {"op": "==", "left": 1, "right": 1},
        }
        for i in range(n)
    ]
)


def _planted(x: Any) -> Iterator[str]:
    if isinstance(x, str) and x.startswith("SEEDED-SECRET-"):
        yield x
    elif type(x) is int and abs(x) >= 10**9:
        yield str(x)
    elif isinstance(x, dict):
        for k, v in x.items():
            yield from _planted(k)
            yield from _planted(v)
    elif isinstance(x, list):
        for v in x:
            yield from _planted(v)


def _expr_ok(e: Any, depth: int, op: str) -> bool:
    if depth > 4:
        return False
    if type(e) is int:
        return abs(e) <= MAX_INT
    if isinstance(e, str):
        m = re.fullmatch(r"(pre|post|input)\.([A-Za-z0-9_]{1,128})", e)
        schema = SAFE.get(op + ".input" if m and m[1] == "input" else op, {})
        return m is not None and schema.get(m[2]) == "int"
    return (
        isinstance(e, dict)
        and len(e) == 1
        and next(iter(e)) in ("add", "sub")
        and isinstance(args := next(iter(e.values())), list)
        and len(args) == 2
        and all(_expr_ok(a, depth + 1, op) for a in args)
    )


def _cmp_ok(c: Any, op: str) -> bool:
    return (
        isinstance(c, dict)
        and set(c) == {"op", "left", "right"}
        and isinstance(c["op"], str)
        and c["op"] in PY_OPS
        and _expr_ok(c["left"], 1, op)
        and _expr_ok(c["right"], 1, op)
    )


def _in_grammar(rs: list[Any]) -> bool:
    ids = [r.get("id") for r in rs if isinstance(r, dict)]
    return (
        len(rs) <= 32
        and len(ids) == len(rs)
        and all(isinstance(i, str) for i in ids)
        and len(set(ids)) == len(ids)
        and all(
            set(r) <= {"id", "operation", "when", "expect"}
            and re.fullmatch(r"[a-z0-9_]{1,128}", r["id"])
            and isinstance(r.get("operation"), str)
            and r["operation"] in SAFE
            and isinstance(when := r.get("when", []), list)
            and len(when) <= 8
            and all(_cmp_ok(c, r["operation"]) for c in when)
            and _cmp_ok(r.get("expect"), r["operation"])
            for r in rs
        )
    )


# Feature: business-invariant-engine, Property 3: Rule grammar is closed
# **Validates: Requirements 1.1, 1.2, 1.3, 2.5**
@given(
    rs=rule_lists,
    snap=st.dictionaries(
        st.sampled_from(["pre", "post", "input"]) | st.text(max_size=3),
        json_like,
        max_size=4,
    ),
)
def test_prop_rule_validation(rs: list[Any], snap: dict[str, Any]) -> None:
    sdk_config._sdk = None
    try:
        sdk = init(
            "https://c.example",
            KEY,
            safe_fields=SAFE,
            invariants=rs,
            start_sender=False,
        )
    except ConfigurationError as e:
        msg = str(e)
        assert msg.startswith("invariants")
        for value in _planted(rs):
            assert value not in msg
        return
    assert _in_grammar(rs)
    stored = sdk.config.invariants
    assert sum(len(v) for v in stored.values()) == len(rs)
    for group in stored.values():
        for rule in group:
            r = evaluate(rule, snap)
            assert r is None or r["result"] in RESULTS


# --- CP-8 ---

P8_SAFE = {"op": {"a": "int", "f": "float", "b": "bool", "s": "str", "token": "str"}}
p8_values = (
    st.none()
    | st.booleans()
    | st.integers()
    | st.floats(allow_nan=False)
    | st.text(max_size=4)
    | st.just({"password": "SEEDED-SECRET-1"})
)
p8_states = st.dictionaries(
    st.sampled_from(["a", "f", "b", "s", "token", "x", "password"]),
    p8_values,
    max_size=7,
)


# Feature: business-invariant-engine, Property 8: No rules, no change
# **Validates: Requirements 1.5**
@given(pre=p8_states, post=p8_states)
def test_prop_no_rules_unchanged(pre: dict[str, Any], post: dict[str, Any]) -> None:
    sdk_config._sdk = None
    sdk = init("https://c.example", KEY, safe_fields=P8_SAFE, start_sender=False)
    token = set_trace(UUID("00000000-0000-0000-0000-0000000000aa"))
    try:
        eid = capture_state("op", pre, post)
    finally:
        reset_trace(token)
    pre_f = apply_schema("op", pre, P8_SAFE)
    post_f = apply_schema("op", post, P8_SAFE)
    assert pre_f is not None and post_f is not None
    (event,) = sdk.queue.drain()
    assert event["event_id"] == str(eid)
    assert event["type"] == "state_snapshot"
    assert set(event["safe_payload"]) == {"pre", "post"}
    assert event["safe_payload"] == redact({"pre": pre_f[0], "post": post_f[0]})
    assert event["missing_fields"] == [f"pre.{f}" for f in pre_f[1]] + [
        f"post.{f}" for f in post_f[1]
    ]
    assert sdk.queue.get_drop_count() == 0
