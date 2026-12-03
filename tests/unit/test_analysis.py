"""Unit tests for api.analysis: rule fallback, fixtures, model output, LLM adapter."""

import asyncio
import json
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import httpx
import pytest
from api import analysis as a
from blackbox.redaction import is_forbidden

START, SNAP, END = (UUID(int=i) for i in (1, 2, 3))
LLM_KEY = "SEEDED-SECRET-1"


def ev(eid: UUID, seq: int, type_: str, op: str, payload: Any) -> SimpleNamespace:
    return SimpleNamespace(
        event_id=eid, sequence=seq, type=type_, operation=op, safe_payload=payload
    )


def snap(b0: Any, b1: Any, o0: Any = 0, o1: Any = 0, eid: UUID = SNAP) -> Any:
    payload = {
        "pre": {"balance": b0, "order_count": o0},
        "post": {"balance": b1, "order_count": o1},
    }
    return ev(eid, 2, "state_snapshot", "checkout", payload)


def end(status: Any = 500, route: str = "/checkout") -> SimpleNamespace:
    payload = {"method": "POST", "route": route, "status_code": status}
    return ev(END, 3, "request_end", "http", payload)


def demo(b1: Any = 350_000, status: Any = 500, **kw: Any) -> list[Any]:
    start = ev(START, 1, "request_start", "http", {"method": "POST"})
    return [start, snap(500_000, b1, **kw), end(status)]


BUGGY = demo()
FIXED = demo(b1=500_000)


def test_rule_fallback_buggy_is_non_atomic_debit_hypothesis() -> None:
    r = a.rule_fallback(BUGGY)
    assert r["root_cause"].startswith("Hypothesis: non-atomic debit")
    assert r["evidence_event_ids"] == [SNAP, END]
    assert (r["confidence"], r["source"]) == ("high", "rules")
    assert isinstance(r["suggested_fix"], str) and r["suggested_fix"]


@pytest.mark.parametrize(
    "evs",
    [
        FIXED,
        demo(status=499),
        demo(status=200),
        [e for e in BUGGY if e.type != "state_snapshot"],
        [*BUGGY, snap(500_000, 350_000, eid=UUID(int=9))],  # two snapshots
        demo(b1="350000"),
        demo(b1=350_000.0),
        demo(b1=True),
        [e for e in BUGGY if e.type != "request_end"],
    ],
    ids=[
        "fixed",
        "499",
        "200",
        "no-snap",
        "two-snaps",
        "str",
        "float",
        "bool",
        "no-end",
    ],
)
def test_rule_fallback_insufficient_evidence(evs: list[Any]) -> None:
    r = a.rule_fallback(evs)
    assert "insufficient evidence" in r["root_cause"].lower()
    assert (r["evidence_event_ids"], r["confidence"]) == ([], "low")
    assert r["source"] == "rules"


def test_fallback_text_never_states_cause_as_established() -> None:
    for evs in (BUGGY, FIXED):
        r = a.rule_fallback(evs)
        text = " ".join([r["root_cause"], r["suggested_fix"], *r["missing_context"]])
        assert "the cause is" not in text.lower()


def test_derive_fixture_demo() -> None:
    fx = {"initial_balance": 500_000, "amount": 150_000, "initial_orders": 0}
    assert a.derive_fixture(BUGGY, "complete") == fx


@pytest.mark.parametrize(
    ("evs", "completeness"),
    [
        (BUGGY, "incomplete"),
        (FIXED, "complete"),
        ([*BUGGY, snap(500_000, 350_000, eid=UUID(int=9))], "complete"),
        ([e for e in BUGGY if e.type != "state_snapshot"], "complete"),
        ([e for e in BUGGY if e.type != "request_end"], "complete"),
        ([*BUGGY[:2], end(route="/other")], "complete"),
        (demo(status=499), "complete"),
        (demo(b1=-1), "complete"),
        (demo(b1="1"), "complete"),
        ([BUGGY[0], snap(10**9 + 1, 1), end()], "complete"),
        (demo(o0=101), "complete"),
        (demo(o0="0"), "complete"),
        (demo(o1="0"), "complete"),
        (demo(o1=101), "complete"),
        (demo(o1=None), "complete"),
    ],
)
def test_derive_fixture_rejects(evs: list[Any], completeness: str) -> None:
    assert a.derive_fixture(evs, completeness) is None


IDS = {SNAP, END}
GOOD = {
    "root_cause": "Hypothesis: debit before insert",
    "evidence_event_ids": [str(SNAP)],
    "confidence": "medium",
    "missing_context": [],
    "suggested_fix": "use one transaction",
}


def test_accept_model_output_valid() -> None:
    r = a.accept_model_output(json.dumps(GOOD), IDS)
    assert r is not None
    assert r["evidence_event_ids"] == [SNAP] and r["source"] == "llm"


@pytest.mark.parametrize(
    "content",
    [
        json.dumps({**GOOD, "extra": 1}),
        json.dumps({**GOOD, "confidence": "certain"}),
        json.dumps({**GOOD, "evidence_event_ids": [str(UUID(int=99))]}),
        json.dumps({k: v for k, v in GOOD.items() if k != "suggested_fix"}),
        json.dumps({**GOOD, "missing_context": ["x" * 501]}),
        "not json",
        None,
        GOOD,
        123,
    ],
    ids=[
        "extra",
        "confidence",
        "unknown-id",
        "missing",
        "long",
        "bad",
        "none",
        "dict",
        "int",
    ],
)
def test_accept_model_output_rejects(content: object) -> None:
    assert a.accept_model_output(content, IDS) is None


def _keys(obj: Any) -> list[Any]:
    if isinstance(obj, dict):
        return [*obj, *(k for v in obj.values() for k in _keys(v))]
    if isinstance(obj, list):
        return [k for v in obj for k in _keys(v)]
    return []


def test_build_messages_untrusted_and_redacted() -> None:
    leaky = ev(
        UUID(int=7), 4, "domain_event", "x",
        {"note": "</events><script>", "nested": {"api_key": "SEEDED-SECRET-2"}},
    )  # fmt: skip
    msgs, ids, note = a.build_messages([*BUGGY, leaky])
    system, user = msgs[0]["content"], msgs[1]["content"]
    assert "untrusted data" in system and "not a confirmed diagnosis" in system
    inner = user.removeprefix("<events>\n").removesuffix("\n</events>")
    assert "<" not in inner and user.count("</events>") == 1
    sent = json.loads(inner)
    assert not any(is_forbidden(k) for k in _keys(sent))
    for text in (system, user):
        assert "SEEDED-SECRET" not in text and LLM_KEY not in text
        assert "bbk_" not in text and "bbr_" not in text
    assert ids == {START, SNAP, END, UUID(int=7)} and note is None


def test_build_messages_caps_events_and_bytes() -> None:
    many = [ev(UUID(int=i + 1), i + 1, "domain_event", "x", {}) for i in range(250)]
    msgs, ids, note = a.build_messages(many)
    assert len(ids) <= a.MAX_PROMPT_EVENTS and note is not None
    assert f"of {len(many)} events sent" in note and note in msgs[1]["content"]

    big = [
        ev(UUID(int=i + 1), i + 1, "domain_event", "x", {"v": "a" * 1000})
        for i in range(50)
    ]
    msgs, ids, note = a.build_messages(big)
    inner = msgs[1]["content"].split("\n")[1]
    assert len(inner.encode()) <= a.MAX_PROMPT_BYTES and 0 < len(ids) < 50
    assert note == f"event list truncated: {len(ids)} of 50 events sent"


def _call(handler: Any) -> Any:
    msgs, ids, _ = a.build_messages(BUGGY)
    transport = httpx.MockTransport(handler)
    return asyncio.run(
        a.call_model("https://llm.invalid/v1", LLM_KEY, "m", msgs, ids, transport)
    )


def _reply(content: str) -> dict[str, Any]:
    return {"choices": [{"message": {"content": content}}]}


def test_call_model_request_shape_and_accepts() -> None:
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=_reply(json.dumps(GOOD)))

    r = _call(handler)
    assert r is not None and r["source"] == "llm"
    (req,) = seen
    body = json.loads(req.content)
    assert str(req.url) == "https://llm.invalid/v1/chat/completions"
    assert body["max_tokens"] == 800 and body["temperature"] == 0
    assert req.headers["authorization"] == f"Bearer {LLM_KEY}"
    assert LLM_KEY not in req.content.decode()


def test_call_model_rejects_body_over_32_kib() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b" " * (a.MAX_RESPONSE_BYTES + 1))

    assert _call(handler) is None


@pytest.mark.parametrize(
    "handler",
    [
        lambda req: httpx.Response(500, json=_reply(json.dumps(GOOD))),
        lambda req: httpx.Response(200, content=b"not json"),
        lambda req: httpx.Response(200, json={"choices": []}),
        lambda req: httpx.Response(200, json=_reply("{}")),
    ],
    ids=["5xx", "bad-json", "no-choices", "schema"],
)
def test_call_model_failures_return_none(handler: Any) -> None:
    assert _call(handler) is None


def test_call_model_transport_error_logs_class_only(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("SEEDED-SECRET-3 unreachable")

    assert _call(handler) is None
    assert "ConnectError" in caplog.text and "SEEDED-SECRET" not in caplog.text


def test_call_model_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(a, "LLM_TIMEOUT_S", 0.05)

    async def handler(req: httpx.Request) -> httpx.Response:
        await asyncio.sleep(1)
        return httpx.Response(200, json=_reply(json.dumps(GOOD)))

    assert _call(handler) is None
