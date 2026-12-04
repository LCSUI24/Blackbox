"""Demo control routes, mounted outside the instrumented app (R16, R18, R23)."""

import asyncio
from typing import Literal
from uuid import UUID

import blackbox
import db
import failure
import httpx
from blackbox.redaction import is_forbidden
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict
from starlette.types import ASGIApp

CHECKOUT_AMOUNT = 150_000
FLUSH_TIMEOUT_S = 3.0  # below the BFF's 5 s upstream timeout (R16.7)

_MESSAGES = {  # one fixed message per code; never request values (R23.1)
    "validation_error": "Request validation failed",
    "demo_busy": "A demo checkout is already running",
    "not_found": "Resource not found",
}


class TriggerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scenario: Literal["success", "failure", "double_charge"]
    variant: Literal["buggy", "fixed"]


class ResetBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_user_id: UUID


class TriggerResult(BaseModel):
    trace_id: UUID | None
    http_status: int
    balance_before: int
    balance_after: int
    order_count: int
    session_user_id: UUID


def _error(status: int, code: str, details: list[dict[str, object]]) -> JSONResponse:
    body = {"error": {"code": code, "message": _MESSAGES[code], "details": details}}
    return JSONResponse(body, status_code=status)


def _field(loc: tuple[object, ...]) -> str | None:
    parts = loc[1:] if loc and loc[0] in ("body", "query", "path") else loc
    redacted = ("<redacted>" if is_forbidden(p) else str(p) for p in parts)
    return ".".join(redacted) or None  # R23.2


def create_demo_app(checkout_app: ASGIApp) -> FastAPI:
    # Imported here: app.py imports this module at load time.
    from app import capture_slot, variant_override

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    lock = asyncio.Lock()
    client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=checkout_app),
        base_url="http://checkout-demo",
    )

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, exc: RequestValidationError) -> JSONResponse:
        details: list[dict[str, object]] = [
            {"event_index": None, "field": _field(tuple(e["loc"])), "reason": e["type"]}
            for e in exc.errors()
        ]
        return _error(422, "validation_error", details)

    @app.post("/trigger", response_model=None)
    async def trigger(body: TriggerBody) -> TriggerResult | JSONResponse:
        if lock.locked():  # no await between check and acquire (R16.11)
            return _error(429, "demo_busy", [])
        async with lock:
            user_id = db.create_demo_user()  # R16.3, R16.12
            before = db.read_balance(user_id)
            slot: dict[str, UUID | None] = {"trace_id": None}
            tokens = (
                failure.request_override.set(body.scenario == "failure"),  # R16.5
                variant_override.set(body.variant),
                capture_slot.set(slot),
                failure.ack_override.set(body.scenario == "double_charge"),
            )
            try:
                r = await client.post(
                    "/checkout", json={"user_id": user_id, "amount": CHECKOUT_AMOUNT}
                )
            finally:  # R17.3: reset even when the call raises
                failure.ack_override.reset(tokens[3])
                capture_slot.reset(tokens[2])
                variant_override.reset(tokens[1])
                failure.request_override.reset(tokens[0])
            await asyncio.to_thread(blackbox.flush, FLUSH_TIMEOUT_S)  # off the loop
            return TriggerResult(
                trace_id=slot["trace_id"],  # None when the SDK is not initialised
                http_status=r.status_code,
                balance_before=before,
                balance_after=db.read_balance(user_id),
                order_count=db.count_orders(user_id),
                session_user_id=UUID(user_id),
            )

    @app.post("/reset", response_model=None)
    async def reset(body: ResetBody) -> Response:
        async with lock:  # never delete a Demo_User mid-trigger
            deleted = db.delete_demo_user(str(body.session_user_id))  # R18.1, R18.2
        return Response(status_code=204) if deleted else _error(404, "not_found", [])

    return app
