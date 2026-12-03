"""Shared error shape (R11.8). Bodies carry codes, field paths and reasons only.

Shape: {"error": {"code", "message", "details": [{"event_index", "field", "reason"}]}}
Never echoes input values: Pydantic `input`, `ctx` and `msg` are discarded (R10.5).
"""

from collections.abc import Mapping, Sequence
from http import HTTPStatus
from typing import Any

from blackbox.redaction import is_forbidden
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

Detail = dict[str, Any]


class ApiError(Exception):
    def __init__(
        self,
        status: int,
        code: str,
        message: str,
        details: list[Detail] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> None:
        super().__init__(code)
        self.status = status
        self.code = code
        self.message = message
        self.details = details or []
        self.headers = dict(headers or {})


def error_response(
    status: int,
    code: str,
    message: str,
    details: list[Detail] | None = None,
    headers: Mapping[str, str] | None = None,
) -> JSONResponse:
    body = {"error": {"code": code, "message": message, "details": details or []}}
    return JSONResponse(body, status_code=status, headers=dict(headers or {}))


def reduce_validation_errors(errors: Sequence[Mapping[str, Any]]) -> list[Detail]:
    """Map Pydantic errors to {event_index, field, reason}; keeps only `loc` and `type`.

    `msg` is dropped because some Pydantic messages embed the input value.
    """
    details: list[Detail] = []
    for err in errors:
        loc = list(err.get("loc", ()))
        if loc and loc[0] in ("query", "path"):
            loc = loc[1:]
        else:
            loc = [p for p in loc if p != "body"]
        event_index = None
        if len(loc) >= 2 and loc[0] == "events" and isinstance(loc[1], int):
            event_index, loc = loc[1], loc[2:]
        # Extra-field names are caller-chosen, so a forbidden one is not echoed (R2.8).
        field = (
            ".".join(
                "<redacted>" if isinstance(p, str) and is_forbidden(p) else str(p)
                for p in loc
            )
            or None
        )
        details.append(
            {
                "event_index": event_index,
                "field": field,
                "reason": str(err.get("type", "invalid")),
            }
        )
    return details


async def _api_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)  # noqa: S101 - registered for ApiError only
    return error_response(exc.status, exc.code, exc.message, exc.details, exc.headers)


async def _validation_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, RequestValidationError)  # noqa: S101
    return error_response(
        422,
        "validation_error",
        "Request validation failed",
        reduce_validation_errors(exc.errors()),
    )


async def _http_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, StarletteHTTPException)  # noqa: S101
    phrase = HTTPStatus(exc.status_code).phrase
    # `exc.detail` is not echoed: it may carry caller-derived text.
    return error_response(
        exc.status_code,
        phrase.lower().replace(" ", "_").replace("-", "_"),
        phrase,
        headers=exc.headers,
    )


def install_error_handlers(app: FastAPI) -> None:
    app.add_exception_handler(ApiError, _api_error)
    app.add_exception_handler(RequestValidationError, _validation_error)
    app.add_exception_handler(StarletteHTTPException, _http_error)
