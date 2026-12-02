from typing import Any
from uuid import UUID

from blackbox import capture_state, get_drop_count, init, record_event
from blackbox import config as sdk_config
from blackbox.context import reset_trace, set_trace
from blackbox.redaction import is_forbidden
from hypothesis import given
from hypothesis import strategies as st

KEY = "bbk_test_0000000000000000000000000000000000000000000"
TRACE = UUID("00000000-0000-0000-0000-0000000000aa")
TYPES: dict[str, type] = {"str": str, "int": int, "float": float, "bool": bool}

# declared names that are forbidden keys get redacted after filtering; that is CP-1
names = st.text("abcdefghij", min_size=1, max_size=6).filter(
    lambda n: not is_forbidden(n)
)
values = st.none() | st.booleans() | st.integers() | st.floats() | st.text(max_size=5)
schemas = st.dictionaries(
    names, st.dictionaries(names, st.sampled_from(list(TYPES)), max_size=5), max_size=4
)
payloads = st.dictionaries(names, values, max_size=8)


def _ok(value: Any, type_name: str) -> bool:
    expected = TYPES[type_name]
    if isinstance(value, bool) and expected is not bool:
        return False
    return isinstance(value, expected)


def _check(
    payload: dict[str, Any], given_: dict[str, Any], spec: dict[str, str], prefix: str
) -> list[str]:
    """Assert only valid declared fields are kept; return the expected missing."""
    expected_missing = [
        prefix + f for f, t in spec.items() if f not in given_ or not _ok(given_[f], t)
    ]
    for field, value in payload.items():
        assert field in spec
        assert _ok(value, spec[field])
        assert value is given_[field] or value == given_[field]
    assert set(payload) == {
        f for f, t in spec.items() if f in given_ and _ok(given_[f], t)
    }
    return expected_missing


# Property 3: CP-3 Safe-Field Schema Enforcement (prop_safe_field_schema)
# **Validates: Requirements 5.2, 5.3, 7.2, 7.3, 7.4, 7.5, 7.7**
@given(
    schema=schemas,
    operation=names,
    use_capture=st.booleans(),
    pre=payloads,
    post=payloads,
)
def test_prop_safe_field_schema(
    schema: dict[str, dict[str, str]],
    operation: str,
    use_capture: bool,
    pre: dict[str, Any],
    post: dict[str, Any],
) -> None:
    previous = sdk_config._sdk
    sdk = init("http://localhost:8000", KEY, safe_fields=schema, start_sender=False)
    token = set_trace(TRACE)
    try:
        if use_capture:
            result = capture_state(operation, pre, post)
        else:
            result = record_event(operation, pre)
        events = sdk.queue.drain()

        if operation not in schema:
            assert result is None
            assert events == []
            assert get_drop_count() == 1
            return

        spec = schema[operation]
        assert get_drop_count() == 0
        (event,) = events
        assert event["event_id"] == str(result)
        assert event["operation"] == operation
        if use_capture:
            assert event["type"] == "state_snapshot"
            assert set(event["safe_payload"]) == {"pre", "post"}
            missing = _check(event["safe_payload"]["pre"], pre, spec, "pre.")
            missing += _check(event["safe_payload"]["post"], post, spec, "post.")
        else:
            assert event["type"] == "domain_event"
            missing = _check(event["safe_payload"], pre, spec, "")
        assert event["missing_fields"] == missing
    finally:
        reset_trace(token)
        sdk_config._sdk = previous
