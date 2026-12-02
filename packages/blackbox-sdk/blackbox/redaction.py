"""Shared recursive forbidden-key redaction, used by the SDK and the API."""

import logging
from typing import Any

logger = logging.getLogger(__name__)

MAX_DEPTH = 16

_FORBIDDEN = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "key",
        "authorization",
        "auth",
        "cookie",
        "session",
        "credential",
        "credentials",
        "credit_card",
        "card_number",
        "cvv",
        "ssn",
        "pin",
    }
)
_FORBIDDEN_SUFFIXES = tuple("_" + word for word in _FORBIDDEN)


class DepthExceeded(ValueError):  # noqa: N818 - name fixed by the design doc
    """Raised when a payload nests dicts/lists deeper than MAX_DEPTH."""


def is_forbidden(key: object) -> bool:
    """Return True if ``key`` normalizes to a forbidden word or ``*_<word>``."""
    norm = str(key).lower().replace("-", "_").replace(".", "_").replace(" ", "_")
    return norm in _FORBIDDEN or norm.endswith(_FORBIDDEN_SUFFIXES)


def redact(obj: Any) -> Any:
    """Return a copy of ``obj`` with every forbidden key removed at any depth.

    Args:
        obj: A JSON-like value (dicts, lists, scalars).

    Returns:
        The redacted copy; non-forbidden keys and values are unchanged.

    Raises:
        DepthExceeded: if dict/list nesting exceeds ``MAX_DEPTH`` (top level = 1).
    """
    removed = [0]
    result = _redact(obj, 1, removed)
    if removed[0]:
        logger.debug("redaction removed %d key(s)", removed[0])  # count only
    return result


def _redact(obj: Any, depth: int, removed: list[int]) -> Any:
    if isinstance(obj, dict | list) and depth > MAX_DEPTH:
        raise DepthExceeded(f"payload nesting exceeds {MAX_DEPTH}")
    if isinstance(obj, dict):
        out: dict[Any, Any] = {}
        for k, v in obj.items():
            if is_forbidden(k):
                removed[0] += 1
            else:
                out[k] = _redact(v, depth + 1, removed)
        return out
    if isinstance(obj, list):
        return [_redact(v, depth + 1, removed) for v in obj]
    return obj
