"""Investigation API: analysis, investigation GET, tests, export, verify.

**Validates: Requirements 1.1, 1.4, 1.7, 1.9, 1.11, 5.1, 5.2, 5.5, 6.1, 7.2**

The LLM is exercised only through ``httpx.MockTransport`` (Req 7.7).
"""

import asyncio
import json
import os
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from api.checkout_v1 import VARIANTS, fixture_json, render, sha256
from api.keys import hash_key
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import FIXED_NOW, FixedClock

KEY = "bbk_test_0000000000000000000000000000000000000000000"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
LLM_KEY = "SEEDED-SECRET-LLM-1"
TRACE = "00000000-0000-0000-0000-0000000000aa"
SNAP_ID = str(UUID(int=0xAA * 100 + 2))
END_ID = str(UUID(int=0xAA * 100 + 3))
HEX_A, HEX_B = "a" * 64, "b" * 64


def _ev(n: int, type_: str, op: str, payload: Any) -> dict[str, Any]:
    return {
        "event_id": str(UUID(int=0xAA * 100 + n)),
        "trace_id": TRACE,
        "sequence": n,
        "recorded_at": "2026-01-01T11:59:59+00:00",
        "type": type_,
        "operation": op,
        "safe_payload": payload,
    }


BUGGY_EVENTS = [
    _ev(1, "request_start", "POST", {}),
    _ev(
        2,
        "state_snapshot",
        "checkout",
        {
            "pre": {"balance": 500_000, "order_count": 0},
            "post": {"balance": 350_000, "order_count": 0},
        },
    ),
    _ev(
        3,
        "request_end",
        "POST /checkout",
        {"method": "POST", "route": "/checkout", "status_code": 500, "duration_ms": 3},
    ),
]


@dataclass
class Env:
    client: TestClient
    engine: AsyncEngine
    incident_id: str
    calls: list[httpx.Request] = field(default_factory=list)

    @property
    def state(self) -> Any:
        return self.client.app.state  # type: ignore[attr-defined]


def _bearer(key: str) -> dict[str, str]:
    return {"Authorization": "Bearer " + key}


def _sql(engine: AsyncEngine, sql: str, **params: Any) -> Any:
    async def q() -> Any:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else None

    return asyncio.run(q())


def _model_reply(evidence: list[str]) -> dict[str, Any]:
    content = {
        "root_cause": "Hypothesis: the debit commits before the insert fails.",
        "evidence_event_ids": evidence,
        "confidence": "medium",
        "missing_context": [],
        "suggested_fix": "Use one transaction.",
    }
    return {"choices": [{"message": {"content": json.dumps(content)}}]}


def _make_env(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    llm: bool,
    replay: bool = False,
) -> Iterator[Env]:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", KEY)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
    for name in ("LLM_BASE_URL", "LLM_API_KEY", "LLM_MODEL", "REPLAY_ENABLED"):
        monkeypatch.delenv("BLACKBOX_" + name, raising=False)
    if replay:
        monkeypatch.setenv("BLACKBOX_REPLAY_ENABLED", "true")
    if llm:
        monkeypatch.setenv("BLACKBOX_LLM_BASE_URL", "https://llm.invalid/v1")
        monkeypatch.setenv("BLACKBOX_LLM_API_KEY", LLM_KEY)
        monkeypatch.setenv("BLACKBOX_LLM_MODEL", "test-model")
    calls: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        calls.append(req)
        return httpx.Response(200, json=_model_reply([SNAP_ID, END_ID]))

    app = create_app(clock=clock)
    app.state.llm_transport = httpx.MockTransport(handler)
    with TestClient(app) as client:
        r = client.post(
            "/api/v1/events/batch", json={"events": BUGGY_EVENTS}, headers=_bearer(KEY)
        )
        assert r.status_code == 202, r.text
        (row,) = _sql(db_engine, "SELECT id FROM incidents")
        yield Env(client, db_engine, str(row.id), calls)


@pytest.fixture
def env(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Env]:
    yield from _make_env(db_engine, db_url, clock, monkeypatch, llm=False)


@pytest.fixture
def llm_env(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[Env]:
    yield from _make_env(db_engine, db_url, clock, monkeypatch, llm=True)


def _analyze(e: Env, key: str = READ_KEY, incident: str | None = None) -> Any:
    iid = incident or e.incident_id
    return e.client.post(f"/api/v1/incidents/{iid}/analysis", headers=_bearer(key))


def _investigation(e: Env) -> Any:
    r = e.client.get(
        f"/api/v1/incidents/{e.incident_id}/investigation", headers=_bearer(READ_KEY)
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_rules_analysis_for_buggy_incident(env: Env) -> None:
    r = _analyze(env)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["source"] == "rules" and body["llm_attempted"] is False
    assert body["confidence"] == "high"
    assert body["root_cause"].startswith("Hypothesis: non-atomic debit")
    assert body["evidence_event_ids"] == [SNAP_ID, END_ID]
    assert body["incident_id"] == env.incident_id
    assert body["created_at"] == "2026-01-01T12:00:00Z"
    assert env.calls == []  # LLM unset: no call
    (row,) = _sql(env.engine, "SELECT source, llm_attempted FROM analyses")
    assert (row.source, row.llm_attempted) == ("rules", False)


def test_llm_analysis_via_mock_transport(llm_env: Env) -> None:
    r = _analyze(llm_env)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["source"], body["llm_attempted"]) == ("llm", True)
    assert body["evidence_event_ids"] == [SNAP_ID, END_ID]
    assert body["missing_context"] == []  # 3 events: nothing truncated
    (req,) = llm_env.calls
    assert str(req.url) == "https://llm.invalid/v1/chat/completions"
    assert req.headers["authorization"] == "Bearer " + LLM_KEY
    assert LLM_KEY not in req.content.decode()  # key only in the header
    assert LLM_KEY not in r.text


def test_truncation_note_in_missing_context(
    llm_env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("api.analysis.MAX_PROMPT_EVENTS", 2)
    r = _analyze(llm_env)
    assert r.status_code == 201, r.text
    # 2 of 3 events sent; the mock cites END_ID, not sent, so the reply is refused.
    assert r.json()["source"] == "rules"

    def reply_snap_only(req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_model_reply([SNAP_ID]))

    llm_env.state.llm_transport = httpx.MockTransport(reply_snap_only)
    body = _analyze(llm_env).json()
    assert body["source"] == "llm"
    assert body["missing_context"] == ["event list truncated: 2 of 3 events sent"]


@pytest.mark.parametrize(
    "field",
    [
        {"root_cause": "debit\x00 first"},
        {"suggested_fix": "one\x00transaction"},
        {"missing_context": ["\x00"]},
    ],
    ids=["root_cause", "suggested_fix", "missing_context"],
)
def test_nul_in_model_reply_falls_back_to_rules(
    llm_env: Env, field: dict[str, Any]
) -> None:
    reply = _model_reply([SNAP_ID, END_ID])
    msg = reply["choices"][0]["message"]
    msg["content"] = json.dumps({**json.loads(msg["content"]), **field})
    llm_env.state.llm_transport = httpx.MockTransport(
        lambda req: httpx.Response(200, json=reply)
    )
    r = _analyze(llm_env)
    assert r.status_code == 201, r.text
    body = r.json()
    assert (body["source"], body["llm_attempted"]) == ("rules", True)
    assert body["root_cause"].startswith("Hypothesis: non-atomic debit")
    (row,) = _sql(llm_env.engine, "SELECT source, llm_attempted FROM analyses")
    assert (row.source, row.llm_attempted) == ("rules", True)


def test_quota_reached_skips_model(llm_env: Env, clock: FixedClock) -> None:
    for i in range(50):
        _sql(
            llm_env.engine,
            "INSERT INTO analyses (project_id, incident_id, root_cause, confidence, "
            "source, llm_attempted, created_at) SELECT project_id, id, 'r', 'low', "
            "'llm', true, :t FROM incidents",
            t=clock.now() - timedelta(hours=23, minutes=i),
        )
    body = _analyze(llm_env).json()
    assert (body["source"], body["llm_attempted"]) == ("rules", False)
    assert llm_env.calls == []
    clock.advance(timedelta(hours=1))  # the oldest attempts leave the 24 h window
    assert _analyze(llm_env).json()["source"] == "llm"
    assert len(llm_env.calls) == 1


def test_busy_llm_slot_gives_rules_without_waiting(llm_env: Env) -> None:
    llm_env.state.llm_slot = asyncio.Semaphore(0)  # another call is in flight
    body = _analyze(llm_env).json()
    assert (body["source"], body["llm_attempted"]) == ("rules", False)
    assert llm_env.calls == []


@pytest.mark.parametrize(
    "headers",
    [{}, _bearer("bbr_unknown_0000000000000000000000000000000000000000"), _bearer(KEY)],
)
@pytest.mark.parametrize("method", ["POST analysis", "GET investigation"])
def test_401(env: Env, headers: dict[str, str], method: str) -> None:
    verb, leaf = method.split()
    r = env.client.request(
        verb, f"/api/v1/incidents/{env.incident_id}/{leaf}", headers=headers
    )
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "unauthorized"
    assert _sql(env.engine, "SELECT id FROM analyses") == []


def test_collector_still_rejects_dashboard_key(env: Env) -> None:
    r = env.client.post(
        "/api/v1/events/batch", json={"events": BUGGY_EVENTS}, headers=_bearer(READ_KEY)
    )
    assert r.status_code == 401


@pytest.mark.parametrize("leaf", ["analysis", "investigation"])
def test_unknown_id_404_and_query_param_422(env: Env, leaf: str) -> None:
    verb = "POST" if leaf == "analysis" else "GET"
    unknown = "00000000-0000-0000-0000-00000000ffff"
    r = env.client.request(
        verb, f"/api/v1/incidents/{unknown}/{leaf}", headers=_bearer(READ_KEY)
    )
    assert r.status_code == 404
    assert r.json()["error"] == {
        "code": "not_found",
        "message": "Resource not found",
        "details": [],
    }
    r = env.client.request(
        verb,
        f"/api/v1/incidents/{env.incident_id}/{leaf}?x=SEEDED-SECRET-9",
        headers=_bearer(READ_KEY),
    )
    assert r.status_code == 422
    assert r.json()["error"]["details"] == [
        {"event_index": None, "field": "x", "reason": "extra_forbidden"}
    ]
    assert "SEEDED-SECRET-9" not in r.text
    assert _sql(env.engine, "SELECT id FROM analyses") == []


def _insert_artifact(e: Env, art_id: str, at: datetime, test_hash: str) -> None:
    _sql(
        e.engine,
        "INSERT INTO test_artifacts (project_id, id, incident_id, adapter, "
        "invariant_id, fixture, code, test_hash, fixture_hash, created_at) "
        "SELECT project_id, :a, id, 'checkout_v1', 'failed_checkout_keeps_balance', "
        '\'{"amount": 150000, "initial_balance": 500000, "initial_orders": 0}\', '
        "'code', :h, :h, :t FROM incidents",
        a=UUID(art_id),
        h=test_hash,
        t=at,
    )


def _run(variant: str, outcome: str) -> dict[str, Any]:
    return {
        "variant": variant,
        "status": "ran",
        "exit_code": 1 if outcome == "FAIL_EXPECTED" else 0,
        "duration_ms": 10,
        "test_hash": HEX_A,
        "fixture_hash": HEX_A,
        "code_sha256": {"buggy": HEX_B, "fixed": HEX_B},
        "failing_line": None,
        "output": "",
        "outcome": outcome,
    }


def test_investigation_nulls_then_latest_rows(env: Env, clock: FixedClock) -> None:
    assert _investigation(env) == {
        "analysis": None,
        "test": None,
        "verification": None,
        "replay_enabled": False,
        "supported_invariant": "failed_checkout_keeps_balance",
    }
    _analyze(env)
    clock.advance(timedelta(seconds=1))
    newest = _analyze(env).json()
    art1 = "00000000-0000-0000-0000-0000000000a1"
    art2 = "00000000-0000-0000-0000-0000000000a2"
    _insert_artifact(env, art1, FIXED_NOW + timedelta(minutes=1), HEX_A)
    _sql(
        env.engine,
        "INSERT INTO verifications (project_id, test_artifact_id, verdict, buggy_run, "
        "fixed_run, started_at, finished_at, created_at) SELECT project_id, :a, "
        "'VERIFIED', :b, :f, :t, :t, :t FROM incidents",
        a=UUID(art1),
        b=json.dumps(_run("buggy", "FAIL_EXPECTED")),
        f=json.dumps(_run("fixed", "PASS")),
        t=FIXED_NOW + timedelta(minutes=2),
    )
    inv = _investigation(env)
    assert inv["analysis"] == newest
    assert inv["test"]["id"] == art1
    assert inv["test"]["invariant_text"] == (
        "A failed checkout leaves balance and order count unchanged"
    )
    assert inv["test"]["fixture"] == {
        "amount": 150_000,
        "initial_balance": 500_000,
        "initial_orders": 0,
    }
    v = inv["verification"]
    assert (v["test_artifact_id"], v["verdict"]) == (art1, "VERIFIED")
    assert (v["test_hash"], v["fixture_hash"]) == (HEX_A, HEX_A)
    assert v["scope"] == "applies only to this test, fixture and bundled code versions"
    assert (v["buggy"]["outcome"], v["fixed"]["outcome"]) == ("FAIL_EXPECTED", "PASS")

    # A newer artifact never shows the older artifact's VERIFIED (Req 6.1).
    _insert_artifact(env, art2, FIXED_NOW + timedelta(minutes=3), HEX_B)
    inv = _investigation(env)
    assert inv["test"]["id"] == art2
    assert inv["verification"] is None


def test_replay_enabled_from_env(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    gen = _make_env(db_engine, db_url, clock, monkeypatch, llm=False, replay=True)
    e = next(gen)
    try:
        assert _investigation(e)["replay_enabled"] is True
    finally:
        gen.close()


# --- task 6.2: test generation and export ---------------------------------------
# **Validates: Requirements 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 5.1, 5.2**

APPROVE = {"invariant_id": "failed_checkout_keeps_balance", "approved": True}
DEMO_FIXTURE = {"initial_balance": 500_000, "amount": 150_000, "initial_orders": 0}
B_READ_KEY = "bbr_test_b000000000000000000000000000000000000000000"


def _generate(e: Env, body: Any, incident: str | None = None) -> Any:
    iid = incident or e.incident_id
    return e.client.post(
        f"/api/v1/incidents/{iid}/tests", json=body, headers=_bearer(READ_KEY)
    )


def _ingest_incident(e: Env, trace: str, events: list[dict[str, Any]]) -> str:
    batch = [{**ev, "trace_id": trace} for ev in events]
    r = e.client.post(
        "/api/v1/events/batch", json={"events": batch}, headers=_bearer(KEY)
    )
    assert r.status_code == 202, r.text
    (row,) = _sql(e.engine, "SELECT id FROM incidents WHERE trace_id = :t", t=trace)
    return str(row.id)


def _reid(evs: list[dict[str, Any]], base: int) -> list[dict[str, Any]]:
    return [{**ev, "event_id": str(UUID(int=base + ev["sequence"]))} for ev in evs]


def _artifact_count(e: Env) -> int:
    (row,) = _sql(e.engine, "SELECT count(*) AS n FROM test_artifacts")
    return int(row.n)


def test_generate_test_renders_template_and_hashes(env: Env) -> None:
    r = _generate(env, APPROVE)
    assert r.status_code == 201, r.text
    body = r.json()
    code = render(DEMO_FIXTURE)
    assert body["code"] == code
    assert body["fixture"] == DEMO_FIXTURE
    assert body["test_hash"] == sha256(code.encode())
    assert body["fixture_hash"] == sha256(fixture_json(DEMO_FIXTURE))
    assert body["invariant_text"] == (
        "A failed checkout leaves balance and order count unchanged"
    )
    assert (body["adapter"], body["incident_id"]) == ("checkout_v1", env.incident_id)
    assert body["created_at"] == "2026-01-01T12:00:00Z"
    # Identical input gives identical bytes and hashes.
    again = _generate(env, APPROVE).json()
    assert again["id"] != body["id"]
    for k in ("code", "test_hash", "fixture_hash"):
        assert again[k] == body[k]


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({**APPROVE, "approved": False}, "approval_required"),
        ({**APPROVE, "approved": "true"}, "approval_required"),
        ({"invariant_id": APPROVE["invariant_id"]}, "approval_required"),
        ({**APPROVE, "invariant_id": "other"}, "unsupported_invariant"),
        ({**APPROVE, "x": 1}, "validation_error"),
    ],
)
def test_generate_test_422(env: Env, body: dict[str, Any], code: str) -> None:
    r = _generate(env, body)
    assert r.status_code == 422
    assert r.json()["error"]["code"] == code
    assert _artifact_count(env) == 0


def test_generate_test_422_order(env: Env) -> None:
    unknown = "00000000-0000-0000-0000-00000000ffff"
    # 401 before body 422
    r = env.client.post(f"/api/v1/incidents/{unknown}/tests", json={"x": 1})
    assert r.status_code == 401
    # body 422 before approval
    assert _generate(env, {"x": 1}, unknown).json()["error"]["code"] == (
        "validation_error"
    )
    # approval / invariant before 404
    no = {**APPROVE, "approved": False}
    assert _generate(env, no, unknown).json()["error"]["code"] == "approval_required"
    other = {**APPROVE, "invariant_id": "other"}
    r = _generate(env, other, unknown)
    assert r.json()["error"]["code"] == "unsupported_invariant"
    # 404 before evidence
    r = _generate(env, APPROVE, unknown)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def _fixed_events() -> list[dict[str, Any]]:
    evs = _reid(BUGGY_EVENTS, 0xBB * 100)
    evs[1] = {
        **evs[1],
        "safe_payload": {
            "pre": {"balance": 500_000, "order_count": 0},
            "post": {"balance": 500_000, "order_count": 0},
        },
    }
    return evs


def _wrong_route_events() -> list[dict[str, Any]]:
    evs = _reid(BUGGY_EVENTS, 0xCC * 100)
    end = evs[2]["safe_payload"]
    evs[2] = {**evs[2], "safe_payload": {**end, "route": "/other"}}
    return evs


@pytest.mark.parametrize(
    ("trace", "events"),
    [
        # fixed variant: no debit observed
        ("00000000-0000-0000-0000-0000000000bb", _fixed_events()),
        # wrong route
        ("00000000-0000-0000-0000-0000000000cc", _wrong_route_events()),
        # incomplete: buggy evidence without request_start
        ("00000000-0000-0000-0000-0000000000dd", _reid(BUGGY_EVENTS, 0xDD * 100)[1:]),
    ],
    ids=["fixed_variant", "wrong_route", "incomplete_trace"],
)
def test_insufficient_evidence(
    env: Env, trace: str, events: list[dict[str, Any]]
) -> None:
    iid = _ingest_incident(env, trace, events)
    r = _generate(env, APPROVE, iid)
    assert r.status_code == 422, r.text
    assert r.json()["error"]["code"] == "insufficient_evidence"
    assert _artifact_count(env) == 0


def test_export_bytes_and_headers(env: Env) -> None:
    art = _generate(env, APPROVE).json()
    r = env.client.get(f"/api/v1/tests/{art['id']}/export", headers=_bearer(READ_KEY))
    assert r.status_code == 200
    assert r.headers["content-type"] == "text/x-python; charset=utf-8"
    name = f"test_checkout_v1_{UUID(art['id']).hex[:8]}.py"
    assert r.headers["content-disposition"] == f'attachment; filename="{name}"'
    (row,) = _sql(env.engine, "SELECT code FROM test_artifacts")
    assert r.content == row.code.encode() == art["code"].encode()


def test_foreign_ids_404(env: Env) -> None:
    art = _generate(env, APPROVE).json()
    _sql(
        env.engine,
        "INSERT INTO projects (name, key_hash, read_key_hash) VALUES ('b', :k, :r)",
        k=hash_key("bbk_test_b000000000000000000000000000000000000000000"),
        r=hash_key(B_READ_KEY),
    )
    b = _bearer(B_READ_KEY)
    r = env.client.get(f"/api/v1/tests/{art['id']}/export", headers=b)
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"
    r = env.client.post(
        f"/api/v1/incidents/{env.incident_id}/tests", json=APPROVE, headers=b
    )
    assert r.status_code == 404
    assert _artifact_count(env) == 1
    r = env.client.get(f"/api/v1/tests/{art['id']}/export", headers=_bearer(KEY))
    assert r.status_code == 401


# --- task 6.3: verify through the inbox/outbox orchestrator ----------------------
# **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.5, 4.6, 5.3, 5.4, 5.5, 7.2**

DEMO = Path(__file__).resolve().parents[2] / "examples" / "checkout-demo"
CODE_SHA = {v: sha256((DEMO / v / "service.py").read_bytes()) for v in VARIANTS}
SCOPE = "applies only to this test, fixture and bundled code versions"


@dataclass
class Replay:
    env: Env
    inbox: Path
    outbox: Path


def _replay_env(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    enabled: bool,
) -> Iterator[Replay]:
    inbox, outbox = tmp_path / "inbox", tmp_path / "outbox"
    inbox.mkdir()
    outbox.mkdir()
    monkeypatch.setenv("BLACKBOX_REPLAY_INBOX", str(inbox))
    monkeypatch.setenv("BLACKBOX_REPLAY_OUTBOX", str(outbox))
    for e in _make_env(db_engine, db_url, clock, monkeypatch, False, enabled):
        yield Replay(e, inbox, outbox)


@pytest.fixture
def replay(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[Replay]:
    yield from _replay_env(db_engine, db_url, clock, monkeypatch, tmp_path, True)


@pytest.fixture
def replay_off(
    db_engine: AsyncEngine,
    db_url: str,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> Iterator[Replay]:
    yield from _replay_env(db_engine, db_url, clock, monkeypatch, tmp_path, False)


@pytest.fixture
def sandbox(replay: Replay, tmp_path: Path) -> Iterator[None]:
    """The real runner, `python -m replay INBOX OUTBOX`, as a background process."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    env = {**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch)}
    env["TMP"] = str(scratch)
    argv = [sys.executable, "-m", "replay", str(replay.inbox), str(replay.outbox)]
    proc = subprocess.Popen(  # noqa: S603
        argv,
        cwd=DEMO,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=10)


@pytest.fixture
def stub_sandbox(replay: Replay) -> Iterator[None]:
    """Answers every job with a PASS result that always reports variant `fixed`."""
    stop = threading.Event()

    def loop() -> None:
        while not stop.is_set():
            for p in replay.inbox.glob("*.json"):
                out = replay.outbox / p.name
                try:
                    if out.exists():
                        continue
                    job = json.loads(p.read_bytes())
                    result = {
                        "variant": "fixed",
                        "status": "ran",
                        "exit_code": 0,
                        "duration_ms": 5,
                        "test_hash": job["test_hash"],
                        "fixture_hash": job["fixture_hash"],
                        "code_sha256": CODE_SHA,
                        "failing_line": None,
                        "output": "1 passed in 0.01s\n",
                    }
                    tmp = replay.outbox / f".{p.name}.tmp"
                    tmp.write_text(json.dumps(result), encoding="utf-8")
                    os.replace(tmp, out)
                except OSError:
                    continue  # job deleted meanwhile
            stop.wait(0.05)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    try:
        yield
    finally:
        stop.set()
        t.join(timeout=5)


def _verify(e: Env, test_id: str, key: str = READ_KEY) -> Any:
    return e.client.post(f"/api/v1/tests/{test_id}/verify", headers=_bearer(key))


def _verification_rows(e: Env) -> list[Any]:
    rows: list[Any] = _sql(
        e.engine,
        "SELECT test_artifact_id, verdict, buggy_run::text AS b, fixed_run::text AS f,"
        " started_at, finished_at FROM verifications",
    )
    return rows


def _assert_stored(e: Env, body: dict[str, Any]) -> None:
    (row,) = _verification_rows(e)
    assert str(row.test_artifact_id) == body["test_artifact_id"]
    assert row.verdict == body["verdict"]
    assert json.loads(row.b) == body["buggy"]
    assert json.loads(row.f) == body["fixed"]
    assert row.started_at == row.finished_at == FIXED_NOW
    assert body["started_at"] == body["finished_at"] == "2026-01-01T12:00:00Z"


def test_verify_verified_with_real_sandbox(replay: Replay, sandbox: None) -> None:
    art = _generate(replay.env, APPROVE).json()
    r = _verify(replay.env, art["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    b, f = body["buggy"], body["fixed"]
    assert (b["outcome"], f["outcome"]) == ("FAIL_EXPECTED", "PASS"), (b, f)
    assert body["verdict"] == "VERIFIED"
    assert body["scope"] == SCOPE
    assert body["test_artifact_id"] == art["id"]
    assert (body["test_hash"], body["fixture_hash"]) == (
        art["test_hash"],
        art["fixture_hash"],
    )
    for run, variant in ((b, "buggy"), (f, "fixed")):
        assert run["variant"] == variant and run["status"] == "ran"
        assert (run["test_hash"], run["fixture_hash"]) == (
            art["test_hash"],
            art["fixture_hash"],
        )
        assert run["code_sha256"] == CODE_SHA
    assert (b["exit_code"], f["exit_code"]) == (1, 0)
    _assert_stored(replay.env, body)
    assert list(replay.inbox.iterdir()) == []  # both job files deleted


def test_wrong_reported_variant_is_inconclusive(
    replay: Replay, stub_sandbox: None
) -> None:
    art = _generate(replay.env, APPROVE).json()
    r = _verify(replay.env, art["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["buggy"]["variant"] == "fixed"  # reported, not requested
    assert body["buggy"]["outcome"] == "INCONCLUSIVE"
    assert body["fixed"]["outcome"] == "PASS"
    assert body["verdict"] == "INCONCLUSIVE"
    _assert_stored(replay.env, body)
    inv = _investigation(replay.env)
    assert inv["verification"] == body


def test_replay_disabled_503(replay_off: Replay) -> None:
    e = replay_off.env
    art = _generate(e, APPROVE).json()
    unknown = "00000000-0000-0000-0000-00000000ffff"
    assert _verify(e, art["id"], KEY).status_code == 401
    assert _verify(e, unknown).status_code == 404  # 404 before 503
    r = _verify(e, art["id"])
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "replay_disabled"
    assert _verification_rows(e) == []
    assert list(replay_off.inbox.iterdir()) == []


def test_verification_quota_429(replay: Replay, clock: FixedClock) -> None:
    e = replay.env
    art = _generate(e, APPROVE).json()
    for i in range(20):
        _sql(
            e.engine,
            "INSERT INTO verifications (project_id, test_artifact_id, verdict, "
            "buggy_run, fixed_run, started_at, finished_at, created_at) "
            "SELECT project_id, :a, 'INCONCLUSIVE', '{}', '{}', :t, :t, :t "
            "FROM incidents",
            a=UUID(art["id"]),
            t=clock.now() - timedelta(hours=23, minutes=i),
        )
    r = _verify(e, art["id"])
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "verification_quota"
    assert len(_verification_rows(e)) == 20
    assert list(replay.inbox.iterdir()) == []


def test_replay_busy_429(replay: Replay) -> None:
    e = replay.env
    art = _generate(e, APPROVE).json()
    e.state.replay_lock = lock = asyncio.Lock()
    asyncio.run(lock.acquire())  # another verification is in flight
    r = _verify(e, art["id"])
    assert r.status_code == 429
    assert r.json()["error"]["code"] == "replay_busy"
    assert r.headers["retry-after"] == "5"
    assert _verification_rows(e) == []
    assert list(replay.inbox.iterdir()) == []


def test_no_sandbox_times_out_inconclusive(
    replay: Replay, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("api.investigation.RESULT_TIMEOUT_S", 0.5)
    art = _generate(replay.env, APPROVE).json()
    r = _verify(replay.env, art["id"])
    assert r.status_code == 201, r.text
    body = r.json()
    for run, variant in ((body["buggy"], "buggy"), (body["fixed"], "fixed")):
        assert (run["outcome"], run["status"]) == ("INCONCLUSIVE", "missing")
        assert run["variant"] == variant and run["output"] == ""
    assert body["verdict"] == "INCONCLUSIVE"
    _assert_stored(replay.env, body)
    assert list(replay.inbox.iterdir()) == []
