"""Per-operation safe-field schema filter, applied before redaction and enqueue."""

from collections.abc import Mapping
from typing import Any

_TYPES: dict[str, type] = {"str": str, "int": int, "float": float, "bool": bool}


def apply_schema(
    operation: str,
    payload: Mapping[str, Any],
    safe_fields: Mapping[str, Mapping[str, str]],
) -> tuple[dict[str, Any], list[str]] | None:
    """Keep only declared fields of the declared type for ``operation``.

    Args:
        operation: Operation name looked up in ``safe_fields``.
        payload: Captured payload; undeclared fields are dropped.
        safe_fields: ``{operation: {field: type_name}}`` where ``type_name`` is
            one of ``str``, ``int``, ``float``, ``bool``.

    Returns:
        ``None`` if the operation is undeclared (caller drops and counts),
        else ``(filtered, missing_fields)`` where ``missing_fields`` lists
        declared fields that were absent, wrongly typed, or strings with NUL.

    Raises:
        KeyError: If the schema names an unknown type; callers swallow it.
    """
    spec = safe_fields.get(operation)
    if spec is None:
        return None
    filtered: dict[str, Any] = {}
    missing: list[str] = []
    for field, type_name in spec.items():
        expected = _TYPES[type_name]
        value = payload.get(field)
        # bool subclasses int; reject it for int/float fields (R7.4)
        wrong_bool = isinstance(value, bool) and expected is not bool
        # the API rejects NUL (PostgreSQL can't store it); drop the field, not the batch
        nul = isinstance(value, str) and "\x00" in value
        if field not in payload or wrong_bool or nul or not isinstance(value, expected):
            missing.append(field)
        else:
            filtered[field] = value
    return filtered, missing
