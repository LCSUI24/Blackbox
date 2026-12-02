"""Exception sanitizer: class name and raising-frame location only (R9.5)."""

import os
import traceback
from pathlib import Path


def sanitize_exception(
    exc: BaseException, app_root: str | None = None
) -> dict[str, str | int | None]:
    """Reduce an exception to safe metadata.

    Args:
        exc: The exception to describe. Its message, args and locals are never
            read (no ``str(exc)``/``repr(exc)``).
        app_root: Directory the file path is made relative to. Defaults to the
            current working directory at call time.

    Returns:
        ``{"exception_type", "file", "function", "line"}``. ``file`` is relative
        to ``app_root`` (POSIX separators) or just the basename when outside it.
        Location fields are ``None`` when there is no traceback.
    """
    tb = exc.__traceback__
    while tb is not None and tb.tb_next is not None:
        tb = tb.tb_next  # innermost frame is the one that raised
    if tb is None:
        return {
            "exception_type": type(exc).__name__,
            "file": None,
            "function": None,
            "line": None,
        }
    frame = traceback.extract_tb(tb, limit=1)[0]
    return {
        "exception_type": type(exc).__name__,
        "file": _relative_file(frame.filename, app_root or os.getcwd()),
        "function": frame.name,
        "line": frame.lineno,
    }


def _relative_file(filename: str, app_root: str) -> str:
    path = Path(filename).resolve()
    try:
        return path.relative_to(Path(app_root).resolve()).as_posix()
    except ValueError:  # outside app_root (or another drive): never leak an abs path
        return path.name
