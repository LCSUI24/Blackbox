"""Declarative business invariants: rule validation and a pure interpreter.

Rules are data only. Evaluation walks the allowlisted Comparisons and
``add``/``sub`` Expressions; nothing in a rule is ever executed or imported.
Error messages name the rule id (or index) and the position path, never a value.
"""

import copy
import operator
import re
from collections.abc import Callable, Mapping, Sequence
from typing import Any

OPS: dict[str, Callable[[int, int], bool]] = {
    "==": operator.eq,
    "!=": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}
ID = re.compile(r"[a-z0-9_]{1,128}")
REF = re.compile(r"(pre|post|input)\.([A-Za-z0-9_]{1,128})")
MAX_DEPTH = 4
MAX_RULES = 32
MAX_WHEN = 8
MAX_INT = 2**53 - 1  # Safe_Integer bound, also safe for JSON and the dashboard
Rule = Mapping[str, Any]  # validated rule, stored as given (deep-copied)

_RULE_KEYS = {"id", "operation", "when", "expect"}
_CMP_KEYS = {"op", "left", "right"}


class RuleError(ValueError):
    """Invalid rule. Message: ``invariants[<id or index>].<path>: <reason>``."""


def _safe_int(x: object) -> bool:
    return type(x) is int and abs(x) <= MAX_INT  # `type is` so bool fails


def validate_rules(
    rules: Sequence[object], safe_fields: Mapping[str, Mapping[str, str]]
) -> dict[str, tuple[Rule, ...]]:
    """Validate rules against the grammar and group them by operation.

    Args:
        rules: Invariant_Rule entries passed to ``init(invariants=...)``.
        safe_fields: The validated ``{operation: {field: type}}`` schema.

    Returns:
        ``{operation: (rule, ...)}`` with deep-copied rules in input order.

    Raises:
        RuleError: On the first invalid rule or when Rule_Limits are exceeded.
    """
    if not isinstance(rules, list | tuple):
        raise RuleError("invariants: must be a list")
    if len(rules) > MAX_RULES:
        raise RuleError(f"invariants: at most {MAX_RULES} rules")
    out: dict[str, list[Rule]] = {}
    seen: set[str] = set()
    for index, rule in enumerate(rules):
        rid = rule.get("id") if isinstance(rule, Mapping) else None
        valid_id = isinstance(rid, str) and ID.fullmatch(rid) is not None
        label = f"invariants[{rid if valid_id else index}]"  # never echo a bad id

        def fail(path: str, reason: str, label: str = label) -> RuleError:
            return RuleError(
                f"{label}.{path}: {reason}" if path else f"{label}: {reason}"
            )

        if not isinstance(rule, Mapping):
            raise fail("", "must be an object")
        if not set(rule) <= _RULE_KEYS:
            raise fail("", "unknown key")
        for key in ("id", "operation", "expect"):
            if key not in rule:
                raise fail(key, "required")
        if not isinstance(rid, str) or not valid_id:
            raise fail("id", "must match [a-z0-9_]{1,128}")
        if rid in seen:
            raise fail("id", "duplicate id")
        seen.add(rid)
        op_name = rule["operation"]
        if not isinstance(op_name, str) or op_name not in safe_fields:
            raise fail("operation", "not declared in safe_fields")
        fields = (safe_fields[op_name], safe_fields.get(f"{op_name}.input", {}))
        when = rule.get("when", [])
        if not isinstance(when, list):
            raise fail("when", "must be a list")
        if len(when) > MAX_WHEN:
            raise fail("when", f"at most {MAX_WHEN} comparisons")
        for i, cmp in enumerate(when):
            _comparison(cmp, f"when[{i}]", fields, fail)
        _comparison(rule["expect"], "expect", fields, fail)
        out.setdefault(op_name, []).append(copy.deepcopy(dict(rule)))
    return {op: tuple(rs) for op, rs in out.items()}


def _comparison(
    cmp: object,
    path: str,
    fields: tuple[Mapping[str, str], Mapping[str, str]],
    fail: Callable[[str, str], RuleError],
) -> None:
    if not isinstance(cmp, Mapping) or set(cmp) != _CMP_KEYS:
        raise fail(path, "must be an object with exactly op, left, right")
    op = cmp["op"]
    if not isinstance(op, str) or op not in OPS:
        raise fail(f"{path}.op", "unknown operator")
    for side in ("left", "right"):
        _expression(cmp[side], 1, f"{path}.{side}", fields, fail)


def _expression(
    x: object,
    depth: int,
    path: str,
    fields: tuple[Mapping[str, str], Mapping[str, str]],
    fail: Callable[[str, str], RuleError],
) -> None:
    if depth > MAX_DEPTH:
        raise fail(path, f"nesting deeper than {MAX_DEPTH}")
    if isinstance(x, bool | int | float):
        if not _safe_int(x):
            raise fail(path, "literal must be a safe integer")
        return
    if isinstance(x, str):
        m = REF.fullmatch(x)
        if m is None:
            raise fail(path, "malformed field reference")
        schema = fields[1] if m.group(1) == "input" else fields[0]
        if schema.get(m.group(2)) != "int":
            raise fail(path, "field reference must name a declared int field")
        return
    if isinstance(x, Mapping) and len(x) == 1:
        ((key, args),) = x.items()
        if key in ("add", "sub") and isinstance(args, list) and len(args) == 2:
            for i, arg in enumerate(args):
                _expression(arg, depth + 1, f"{path}.{key}[{i}]", fields, fail)
            return
    raise fail(path, "invalid expression")


def evaluate(rule: Rule, snapshot: Mapping[str, Any]) -> dict[str, Any] | None:
    """Evaluate one validated rule against a (redacted) snapshot payload.

    Args:
        rule: A rule returned by ``validate_rules``.
        snapshot: ``{"pre", "post", "input"}``; non-dict roots count as empty.

    Returns:
        The Result_Event payload ``{invariant_id, result, expected, actual,
        missing}``, or ``None`` when a ``when`` Comparison is known to be false.
    """
    missing: set[str] = set()

    def resolve(x: Any) -> int | None:
        if type(x) is int:
            return x
        if isinstance(x, str):
            root, _, name = x.partition(".")
            part = snapshot.get(root) if isinstance(snapshot, Mapping) else None
            value = part.get(name) if isinstance(part, Mapping) else None
            if type(value) is int and abs(value) <= MAX_INT:
                return value
            missing.add(x)
            return None
        ((key, (a, b)),) = x.items()
        ra, rb = resolve(a), resolve(b)  # both sides, so every missing ref is listed
        if ra is None or rb is None:
            return None
        r = ra + rb if key == "add" else ra - rb
        return r if abs(r) <= MAX_INT else None  # overflow is not evidence (2.7)

    undetermined = False
    for cmp in rule.get("when", []):
        left, right = resolve(cmp["left"]), resolve(cmp["right"])
        if left is None or right is None:
            undetermined = True
        elif not OPS[cmp["op"]](left, right):
            return None  # a known-false precondition wins over missing evidence
    expect = rule["expect"]
    actual, expected = resolve(expect["left"]), resolve(expect["right"])
    if missing or undetermined or actual is None or expected is None:
        result = "INSUFFICIENT_EVIDENCE"
    else:
        result = "PASS" if OPS[expect["op"]](actual, expected) else "VIOLATED"
    return {
        "invariant_id": rule["id"],
        "result": result,
        "expected": expected,
        "actual": actual,
        "missing": sorted(missing),
    }
