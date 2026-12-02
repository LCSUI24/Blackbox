from blackbox.schema import apply_schema

SCHEMA = {"checkout": {"amount": "int", "currency": "str", "ok": "bool"}}


def test_undeclared_field_dropped() -> None:
    payload = {"amount": 150_000, "currency": "IDR", "ok": True, "note": "x"}
    assert apply_schema("checkout", payload, SCHEMA) == (
        {"amount": 150_000, "currency": "IDR", "ok": True},
        [],
    )


def test_wrong_type_dropped_and_listed() -> None:
    payload = {"amount": "150000", "currency": "IDR", "ok": True}
    assert apply_schema("checkout", payload, SCHEMA) == (
        {"currency": "IDR", "ok": True},
        ["amount"],
    )


def test_bool_rejected_for_int_field() -> None:
    payload = {"amount": True, "currency": "IDR", "ok": False}
    assert apply_schema("checkout", payload, SCHEMA) == (
        {"currency": "IDR", "ok": False},
        ["amount"],
    )


def test_nul_string_dropped_and_listed() -> None:
    payload = {"amount": 1, "currency": "ID\x00R", "ok": True}
    assert apply_schema("checkout", payload, SCHEMA) == (
        {"amount": 1, "ok": True},
        ["currency"],
    )


def test_absent_field_listed() -> None:
    assert apply_schema("checkout", {"currency": "IDR"}, SCHEMA) == (
        {"currency": "IDR"},
        ["amount", "ok"],
    )


def test_undeclared_operation_returns_none() -> None:
    assert apply_schema("refund", {"amount": 1}, SCHEMA) is None
