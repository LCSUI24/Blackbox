"""Pure ASGI middleware: one trace per HTTP request (Requirement 4).

Reads only ``scope["type"]``, ``scope["method"]`` and, after routing,
``scope["route"].path``. Body, query string, headers, cookies, client IP and
user agent are never read (R9.6).

Operation naming: ``request_start`` uses the method only (e.g. ``"POST"``)
because the route is unknown before the app runs; ``exception`` and
``request_end`` use ``"<METHOD> <route template>"`` (e.g. ``"POST /checkout"``
or ``"GET <unmatched>"``). The resolved path is never used.
"""

import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from typing import Any

from blackbox import context
from blackbox.config import get_sdk
from blackbox.exceptions import sanitize_exception
from blackbox.hooks import _emit_structural

# Local ASGI aliases so starlette stays out of the SDK runtime deps.
Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

UNMATCHED = "<unmatched>"


def _safe(fn: Callable[..., object], *args: Any) -> None:
    """Run one instrumentation call; swallow and count any failure (R4.9)."""
    try:
        fn(*args)
    except Exception:
        _count_drop()


def _count_drop() -> None:
    sdk = get_sdk()
    if sdk is not None:
        sdk.queue.count_drop()


def _route(scope: Scope) -> str:
    template = getattr(scope.get("route"), "path", None)
    return template if isinstance(template, str) else UNMATCHED


class BlackBoxMiddleware:
    """ASGI middleware emitting ``request_start``/``exception``/``request_end``.

    Responses are forwarded unchanged and app exceptions are re-raised as the
    same object. Without ``init(...)`` it is a transparent passthrough.

    Args:
        app: The wrapped ASGI application.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Handle one ASGI connection.

        Args:
            scope: ASGI scope; non-``http`` scopes pass straight through.
            receive: ASGI receive callable, passed through untouched.
            send: ASGI send callable; every message is forwarded unchanged.
        """
        if scope["type"] != "http" or get_sdk() is None:
            await self.app(scope, receive, send)
            return

        method = str(scope.get("method", ""))
        status: list[int] = []  # set by the first http.response.start

        async def wrapped_send(message: Message) -> None:
            if message["type"] == "http.response.start" and not status:
                _safe(lambda: status.append(int(message["status"])))
            await send(message)

        try:
            token = context.set_trace(uuid.uuid4())
            start = time.monotonic()
        except Exception:
            _count_drop()
            token = None
        if token is None:  # outside the except so app errors don't chain onto it
            await self.app(scope, receive, send)
            return
        try:
            _safe(_emit_structural, "request_start", method, {})
            try:
                await self.app(scope, receive, wrapped_send)
            except Exception as exc:
                _safe(self._emit_exception, scope, method, exc)
                _safe(self._emit_end, scope, method, start, status)
                raise
            _safe(self._emit_end, scope, method, start, status)
        finally:
            _safe(context.reset_trace, token)

    @staticmethod
    def _emit_exception(scope: Scope, method: str, exc: BaseException) -> None:
        sdk = get_sdk()
        app_root = sdk.config.app_root if sdk else None
        payload = sanitize_exception(exc, app_root)
        _emit_structural("exception", f"{method} {_route(scope)}", payload)

    @staticmethod
    def _emit_end(scope: Scope, method: str, start: float, status: list[int]) -> None:
        route = _route(scope)
        _emit_structural(
            "request_end",
            f"{method} {route}",
            {
                "method": method,
                "route": route,
                # 500 when the app raised before sending http.response.start
                "status_code": status[0] if status else 500,
                "duration_ms": int((time.monotonic() - start) * 1000),
            },
        )
