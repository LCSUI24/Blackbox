"""Unit tests for blackbox.exceptions.sanitize_exception (R9.5)."""

import json
from pathlib import Path

from blackbox.exceptions import sanitize_exception

SECRET = "SEEDED-SECRET-1"  # noqa: S105 - obviously fake planted secret
HERE = Path(__file__).resolve()


class SecretError(Exception):
    def __str__(self) -> str:  # pragma: no cover - must never be called
        raise AssertionError("sanitize_exception called str(exc)")

    def __repr__(self) -> str:  # pragma: no cover - must never be called
        raise AssertionError("sanitize_exception called repr(exc)")


def _inner(password: str) -> None:
    local_secret = password  # noqa: F841 - planted local
    raise SecretError(password, {"token": password})


def _outer() -> None:
    _inner(SECRET)


def _caught() -> BaseException:
    try:
        _outer()
    except SecretError as exc:
        return exc
    raise AssertionError("not raised")


def test_secret_never_in_output() -> None:
    out = sanitize_exception(_caught(), app_root=str(HERE.parents[2]))
    assert SECRET not in json.dumps(out)
    assert set(out) == {"exception_type", "file", "function", "line"}


def test_innermost_frame_relative_to_root() -> None:
    out = sanitize_exception(_caught(), app_root=str(HERE.parents[2]))
    assert out["exception_type"] == "SecretError"
    assert out["file"] == "tests/unit/test_sdk_exceptions.py"
    assert out["function"] == "_inner"
    assert isinstance(out["line"], int)


def test_file_outside_root_is_basename(tmp_path: Path) -> None:
    out = sanitize_exception(_caught(), app_root=str(tmp_path))
    assert out["file"] == "test_sdk_exceptions.py"


def test_no_traceback() -> None:
    out = sanitize_exception(SecretError(SECRET))
    assert out == {
        "exception_type": "SecretError",
        "file": None,
        "function": None,
        "line": None,
    }
