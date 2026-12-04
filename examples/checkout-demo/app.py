"""Checkout demo app factory (R1.1, R2.1). The variant only swaps `checkout()`."""

import logging
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from contextvars import ContextVar
from uuid import UUID

import blackbox
import db
from blackbox.context import get_trace_id
from config import Settings
from demo import create_demo_app
from failure import OrderInsertError
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.applications import Starlette
from starlette.routing import Mount

SAFE_FIELDS = {
    "checkout": {"balance": "int", "order_count": "int"},
    "checkout.input": {"amount": "int"},
}
DEBIT_RULE = {
    "id": "checkout_debits_once",
    "operation": "checkout",
    "when": [
        {
            "op": "==",
            "left": "post.order_count",
            "right": {"add": ["pre.order_count", 1]},
        }
    ],
    "expect": {
        "op": "==",
        "left": "post.balance",
        "right": {"sub": ["pre.balance", "input.amount"]},
    },
}

logger = logging.getLogger(__name__)

# Set only by demo.py around its in-process /checkout call (R16.6, R16.7).
variant_override: ContextVar[str | None] = ContextVar("demo_variant", default=None)
capture_slot: ContextVar[dict[str, UUID | None] | None] = ContextVar(
    "demo_capture", default=None
)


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
async def _lifespan(_: object) -> AsyncIterator[None]:
    try:
        db.read_balance(db.SEED_USER_ID)
    except LookupError:
        db.seed_user()  # only when missing, so restarts keep existing demo state
    yield


def create_app(variant: str) -> FastAPI:
    _load_checkout(variant)  # rejects an unknown variant before loading both
    checkouts = {v: _load_checkout(v) for v in ("buggy", "fixed")}
    app = FastAPI(title=f"checkout-demo ({variant})", lifespan=_lifespan)
    app.add_middleware(blackbox.BlackBoxMiddleware)  # passthrough until init()

    @app.post("/checkout")
    def checkout_route(body: CheckoutBody) -> JSONResponse:
        checkout = checkouts[variant_override.get() or variant]
        user_id = str(body.user_id)
        pre = _state(user_id)
        try:
            checkout(user_id, body.amount)
            ok = True
        except OrderInsertError:
            ok = False  # handled 500 (R1.3)
        blackbox.capture_state(  # R1.8/R2.8
            "checkout", pre=pre, post=_state(user_id), inputs={"amount": body.amount}
        )
        slot = capture_slot.get()
        if slot is not None:  # demo-triggered calls only; the response is unchanged
            slot["trace_id"] = get_trace_id()
        return JSONResponse({"ok": ok}, status_code=200 if ok else 500)

    return app


def compose(checkout_app: FastAPI) -> Starlette:
    """Outer app: uninstrumented /demo beside the instrumented app (R16.4)."""
    return Starlette(
        routes=[
            Mount("/demo", create_demo_app(checkout_app)),  # first: matched in order
            Mount("/", checkout_app),
        ],
        lifespan=_lifespan,  # Starlette skips lifespans of mounted apps
    )


def create_app_from_env() -> FastAPI | Starlette:
    """Zero-arg factory for `uvicorn app:create_app_from_env --factory`."""
    settings = Settings()  # type: ignore[call-arg]  # variant comes from env
    key = settings.sdk_project_key
    if settings.demo_enabled and not (key and key.startswith("bbk_")):
        msg = "SDK_PROJECT_KEY must start with 'bbk_' when CHECKOUT_DEMO_ENABLED=true"
        logger.error(msg)  # names the variable only, never the value (R16.13)
        raise RuntimeError(msg)
    if settings.db_path is not None:
        db.configure(settings.db_path)
    if settings.sdk_collector_url and key:
        blackbox.init(
            settings.sdk_collector_url,
            key,
            safe_fields=SAFE_FIELDS,
            invariants=[DEBIT_RULE],
        )
    app = create_app(settings.variant)
    return compose(app) if settings.demo_enabled else app
