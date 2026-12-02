"""CP-9 SDK non-interference: SDK faults never change the response or exception.

**Property 9: CP-9 SDK Non-Interference**
**Validates: Requirements 4.8, 4.9, 5.7, 8.7**

Each test compares the instrumented checkout demo, with one SDK internal made
to fail, against the same app with no SDK installed (middleware passthrough).
"""

from collections.abc import Callable, Iterator
from pathlib import Path

import blackbox
import db
import httpx
import pytest
from app import SAFE_FIELDS, create_app
from blackbox import config as sdk_config
from blackbox import hooks, middleware
from blackbox.config import SDK
from failure import FailureToggle
from fastapi import FastAPI
from fastapi.testclient import TestClient

KEY = "bbk_test_0000000000000000000000000000000000000000000"
URL = "http://127.0.0.1:9"  # nothing listens; the sender case uses a mock transport
BODY = {"user_id": db.SEED_USER_ID, "amount": 150_000}
BOOM = RuntimeError("SEEDED-SECRET-1")  # module-level so identity can be asserted

Response = tuple[int, list[tuple[str, str]], bytes]


def _raise(*_: object, **__: object) -> None:
    raise RuntimeError("injected SDK fault")


@pytest.fixture(autouse=True)
def _restore_sdk(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(sdk_config, "_sdk", None)
    yield
    sdk = sdk_config.get_sdk()
    if sdk is not None and sdk.sender is not None:
        sdk.sender.stop()


def _checkout(tmp_path: Path, name: str, fail: bool, toggle: FailureToggle) -> Response:
    """One checkout on a freshly seeded SQLite file; returns the raw response."""
    db.configure(tmp_path / f"{name}.sqlite3")  # checkout_db restores the path
    db.seed_user()
    if fail:
        toggle.enable()
    else:
        toggle.disable()
    r = TestClient(create_app("buggy")).post("/checkout", json=BODY)
    return r.status_code, r.headers.multi_items(), r.content


def _assert_unaffected(
    tmp_path: Path, toggle: FailureToggle, fail: bool, install: Callable[[], SDK]
) -> SDK:
    baseline = _checkout(tmp_path, "baseline", fail, toggle)
    assert baseline[0] == (500 if fail else 200)
    sdk = install()
    assert _checkout(tmp_path, "faulty", fail, toggle) == baseline
    assert db.read_balance(db.SEED_USER_ID) == 350_000  # buggy debits either way
    return sdk


def _init(**kwargs: object) -> SDK:
    return blackbox.init(URL, KEY, safe_fields=SAFE_FIELDS, **kwargs)  # type: ignore[arg-type]


FAIL = pytest.mark.parametrize("fail", [False, True], ids=["200", "handled500"])


@FAIL
def test_sdk_noninterference_hook(
    checkout_db: Path,
    fail_order_insert: FailureToggle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
) -> None:
    def install() -> SDK:
        monkeypatch.setattr(hooks, "apply_schema", _raise)  # capture_state fails
        return _init(start_sender=False)

    sdk = _assert_unaffected(tmp_path, fail_order_insert, fail, install)
    assert [e["type"] for e in sdk.queue.drain()] == ["request_start", "request_end"]
    assert sdk.queue.get_drop_count() == 1


@FAIL
def test_sdk_noninterference_queue(
    checkout_db: Path, fail_order_insert: FailureToggle, tmp_path: Path, fail: bool
) -> None:
    def install() -> SDK:
        sdk = _init(start_sender=False, queue_capacity=1)
        assert sdk.queue.enqueue({"filler": True})  # queue is now full
        return sdk

    sdk = _assert_unaffected(tmp_path, fail_order_insert, fail, install)
    assert sdk.queue.get_drop_count() == 3  # start, snapshot, end all dropped


@FAIL
def test_sdk_noninterference_sender(
    checkout_db: Path, fail_order_insert: FailureToggle, tmp_path: Path, fail: bool
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    def install() -> SDK:
        sdk = _init(start_sender=True)
        assert sdk.sender is not None
        sdk.sender._client = httpx.Client(transport=httpx.MockTransport(refuse))
        return sdk

    sdk = _assert_unaffected(tmp_path, fail_order_insert, fail, install)
    blackbox.flush()  # delivery fails twice; nothing escapes
    assert sdk.queue.get_drop_count() == 3


MIDDLEWARE_FAULTS = {
    "emit_structural": (middleware, "_emit_structural"),
    "sanitize_exception": (middleware, "sanitize_exception"),
    "set_trace": (middleware.context, "set_trace"),
    "reset_trace": (middleware.context, "reset_trace"),
    "redact": (hooks, "redact"),
}


@FAIL
@pytest.mark.parametrize("fault", list(MIDDLEWARE_FAULTS))
def test_sdk_noninterference_middleware(
    checkout_db: Path,
    fail_order_insert: FailureToggle,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    fail: bool,
    fault: str,
) -> None:
    def install() -> SDK:
        monkeypatch.setattr(*MIDDLEWARE_FAULTS[fault], _raise)
        return _init(start_sender=False)

    _assert_unaffected(tmp_path, fail_order_insert, fail, install)


def _boom_app() -> FastAPI:
    app = FastAPI()

    @app.get("/boom")
    def boom() -> None:
        raise BOOM

    app.add_middleware(blackbox.BlackBoxMiddleware)
    return app


@pytest.mark.parametrize("fault", ["none", "queue_full", *MIDDLEWARE_FAULTS])
def test_sdk_noninterference_unhandled_exception_same_object(
    monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    with pytest.raises(RuntimeError) as baseline:
        TestClient(_boom_app()).get("/boom")
    assert baseline.value is BOOM

    sdk = _init(start_sender=False, queue_capacity=1 if fault == "queue_full" else 10)
    if fault == "queue_full":
        assert sdk.queue.enqueue({"filler": True})
    elif fault in MIDDLEWARE_FAULTS:
        monkeypatch.setattr(*MIDDLEWARE_FAULTS[fault], _raise)
    with pytest.raises(RuntimeError) as caught:
        TestClient(_boom_app()).get("/boom")
    assert caught.value is BOOM
    assert BOOM.__context__ is None and BOOM.__cause__ is None  # no SDK chaining
