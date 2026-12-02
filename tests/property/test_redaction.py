import re
from typing import Any

from blackbox.redaction import MAX_DEPTH, is_forbidden, redact
from hypothesis import given
from hypothesis import strategies as st

# Copied from security.md, independent of blackbox.redaction.
WORDS = [
    "password", "passwd", "secret", "token", "key", "authorization", "auth",
    "cookie", "session", "credential", "credentials", "credit_card",
    "card_number", "cvv", "ssn", "pin",
]  # fmt: skip
SEPS = ["_", "-", ".", " "]


def _ref_forbidden(key: str) -> bool:
    norm = re.sub(r"[-. ]", "_", key.lower())
    return any(norm == w or norm.endswith("_" + w) for w in WORDS)


def _ref_strip(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _ref_strip(v) for k, v in obj.items() if not _ref_forbidden(k)}
    if isinstance(obj, list):
        return [_ref_strip(v) for v in obj]
    return obj


@st.composite
def forbidden_keys(draw: st.DrawFn) -> str:
    word = draw(st.sampled_from(WORDS)).replace("_", draw(st.sampled_from(SEPS)))
    word = draw(st.sampled_from([str.lower, str.upper, str.title]))(word)
    prefix = draw(st.sampled_from(["", "db", "X", "access", "set", "api"]))
    return prefix + draw(st.sampled_from(SEPS)) + word if prefix else word


# Mix of forbidden keys, look-alikes and arbitrary text.
keys = st.one_of(
    forbidden_keys(),
    st.sampled_from(["keyboard", "monkey", "pinned", "tokens", "sessionid", "amount"]),
    st.text(max_size=12),
)
scalars = st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=8))


def _json(depth: int) -> st.SearchStrategy[Any]:
    if depth > MAX_DEPTH:
        return scalars
    child = st.deferred(lambda: _json(depth + 1))
    return st.one_of(
        scalars,
        st.dictionaries(keys, child, max_size=3),
        st.lists(child, max_size=3),
    )


payloads = st.dictionaries(keys, _json(2), max_size=4)  # top-level dict = depth 1


def _all_keys(obj: Any) -> list[str]:
    if isinstance(obj, dict):
        return [k for k, v in obj.items() for k in (k, *_all_keys(v))]
    if isinstance(obj, list):
        return [k for v in obj for k in _all_keys(v)]
    return []


# Feature: capture-and-ingestion, Property 1: CP-1 Redaction Completeness
@given(payloads)
def test_prop_redaction_complete(payload: dict[str, Any]) -> None:
    """prop_redaction_complete. **Validates: Requirements 9.2, 9.3, 10.1, 17.1**"""
    out = redact(payload)
    for k in _all_keys(out):
        assert not _ref_forbidden(k) and not is_forbidden(k)


# Feature: capture-and-ingestion, Property 2: CP-2 Redaction Preserves Safe Keys
@given(payloads)
def test_prop_redaction_preserves_safe(payload: dict[str, Any]) -> None:
    """prop_redaction_preserves_safe. **Validates: Requirements 9.2, 9.4, 17.2**"""
    assert redact(payload) == _ref_strip(payload)
