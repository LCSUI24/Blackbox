"""Checkout demo app factory (R1.1, R2.1). The variant only swaps `checkout()`."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from uuid import UUID

import blackbox
import db
from config import Settings
from failure import OrderInsertError
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel

SAFE_FIELDS = {"checkout": {"balance": "int", "order_count": "int"}}


class CheckoutBody(BaseModel):
    user_id: UUID
    amount: int


def _load_checkout(variant: str) -> Callable[[str, int], None]:
    if variant == "buggy":
        from buggy.service import checkout
    elif variant == "fixed":
        from fixed.service import checkout
    else:
        raise ValueError("CHECKOUT_VARIANT must be 'buggy' or 'fixed'")
    return checkout


def _state(user_id: str) -> dict[str, int]:
    try:
        balance = db.read_balance(user_id)
    except LookupError:
        return {}  # unknown user: snapshot records missing fields, response unchanged
    return {"balance": balance, "order_count": db.count_orders(user_id)}


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    try:
        db.read_balance(db.SEED_USER_ID)
    except LookupError:
        db.seed_user()  # only when missing, so restarts keep existing demo state
    yield


def create_app(variant: str) -> FastAPI:
    checkout = _load_checkout(variant)
    app = FastAPI(title=f"checkout-demo ({variant})", lifespan=_lifespan)
    app.add_middleware(blackbox.BlackBoxMiddleware)  # passthrough until init()

    @app.post("/checkout")
    def checkout_route(body: CheckoutBody) -> JSONResponse:
        user_id = str(body.user_id)
        pre = _state(user_id)
        try:
            checkout(user_id, body.amount)
            ok = True
        except OrderInsertError:
            ok = False  # handled 500 (R1.3)
        blackbox.capture_state("checkout", pre=pre, post=_state(user_id))  # R1.8/R2.8
        return JSONResponse({"ok": ok}, status_code=200 if ok else 500)

    return app


def create_app_from_env() -> FastAPI:
    """Zero-arg factory for `uvicorn app:create_app_from_env --factory`."""
    settings = Settings()  # type: ignore[call-arg]  # variant comes from env
    if settings.db_path is not None:
        db.configure(settings.db_path)
    if settings.sdk_collector_url and settings.sdk_project_key:
        blackbox.init(
            settings.sdk_collector_url,
            settings.sdk_project_key,
            safe_fields=SAFE_FIELDS,
        )
    return create_app(settings.variant)
