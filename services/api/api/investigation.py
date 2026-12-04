"""Investigation API (incident-to-verification Req 1, 2, 4, 5, 6).

Every route takes the dashboard key (``require_reader``) and filters by its project.
"""

import asyncio
import json
import os
import time
from contextlib import suppress
from datetime import datetime, timedelta
from typing import Annotated, Any
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, Query, Request, Response
from sqlalchemy import func, insert, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.analysis import build_messages, call_model, derive_fixture, rule_fallback
from api.auth import require_reader
from api.checkout_v1 import (
    DEBIT_INVARIANT,
    INVARIANT,
    TEMPLATES,
    VARIANTS,
    classify,
    fixture_json,
    render,
    sha256,
    verdict,
)
from api.config import Settings
from api.errors import ApiError
from api.reads import _not_found
from api.schemas.investigation import (
    AnalysisView,
    ArtifactView,
    GenerateTestBody,
    Investigation,
    RunView,
    SupportedInvariant,
    VerificationView,
)
from api.schemas.reads import NoQuery
from api.tables import analyses, incidents, test_artifacts, traces, verifications
from api.timeline import get_timeline

router = APIRouter()

Reader = Annotated[UUID, Depends(require_reader)]
NoParams = Annotated[NoQuery, Query()]

LLM_DAILY_QUOTA = 50
INVARIANT_TEXT = {
    INVARIANT: "A failed checkout leaves balance and order count unchanged",
    DEBIT_INVARIANT: (
        "A successful checkout debits the balance once, by the order amount"
    ),
}
SCOPE = "applies only to this test, fixture and bundled code versions"
VERIFY_DAILY_QUOTA = 20
RESULT_TIMEOUT_S = 35.0  # per run (Req 4.6); tests monkeypatch it
POLL_S = 0.2
MAX_RESULT_BYTES = 65536


def _sessionmaker(request: Request) -> async_sessionmaker[AsyncSession]:
    sm: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    return sm


async def _owned_trace(
    session: AsyncSession, project_id: UUID, incident_id: UUID
) -> UUID:
    """Trace id of the reader's incident; 404 for unknown and foreign ids."""
    trace_id = await session.scalar(
        select(incidents.c.trace_id).where(
            incidents.c.project_id == project_id, incidents.c.id == incident_id
        )
    )
    if trace_id is None:
        raise _not_found()
    result: UUID = trace_id
    return result


def supported_invariant(incident_invariant_id: str | None) -> SupportedInvariant | None:
    """None id (http_5xx/exception incidents) → INVARIANT; a TEMPLATES key →
    itself; any other invariant → None (Req 7.5)."""
    if incident_invariant_id in (None, INVARIANT):
        return "failed_checkout_keeps_balance"
    if incident_invariant_id == DEBIT_INVARIANT:
        return "checkout_debits_once"
    return None


async def _incident_invariant(
    session: AsyncSession, project_id: UUID, incident_id: UUID
) -> str | None:
    v: str | None = await session.scalar(
        select(incidents.c.invariant_id).where(
            incidents.c.project_id == project_id, incidents.c.id == incident_id
        )
    )
    return v


def _llm_config(s: Settings) -> tuple[str, str, str] | None:
    key = s.llm_api_key.get_secret_value() if s.llm_api_key else ""
    if s.llm_base_url and key and s.llm_model:
        return s.llm_base_url, key, s.llm_model
    return None


@router.post("/incidents/{id}/analysis", status_code=201)
async def analyze_incident(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    project_id: Reader,
    _q: NoParams,
) -> AnalysisView:
    state = request.app.state
    now: datetime = state.clock.now()
    async with _sessionmaker(request)() as session:
        trace_id = await _owned_trace(session, project_id, id)
        evs = await get_timeline(session, project_id, trace_id)
        attempts = await session.scalar(
            select(func.count()).where(
                analyses.c.project_id == project_id,
                analyses.c.llm_attempted,
                analyses.c.created_at > now - timedelta(hours=24),
            )
        )
    # The session is closed here: no DB connection is held during the model call.
    # shortcut: quota is read before the call, so concurrent requests in several
    # replicas can overshoot 50 slightly; move the count into the slot if that matters.
    cfg = _llm_config(state.settings)
    attempted, result = False, None
    if (
        cfg is not None
        and (attempts or 0) < LLM_DAILY_QUOTA
        and not state.llm_slot.locked()
    ):
        async with state.llm_slot:  # busy slot: skipped above, never waited on
            attempted = True
            messages, sent_ids, note = build_messages(evs)
            result = await call_model(
                *cfg, messages, sent_ids, transport=state.llm_transport
            )
        if result is not None and note is not None:
            result["missing_context"] = [*result["missing_context"], note]
    if result is None:
        result = rule_fallback(evs)
    async with _sessionmaker(request)() as session, session.begin():
        row = (
            await session.execute(
                insert(analyses)
                .values(
                    project_id=project_id,
                    incident_id=id,
                    llm_attempted=attempted,
                    created_at=now,
                    **result,
                )
                .returning(analyses)
            )
        ).one()
    return AnalysisView.model_validate(row, from_attributes=True)


@router.post("/incidents/{id}/tests", status_code=201)
async def generate_test(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    body: GenerateTestBody,
    project_id: Reader,
    _q: NoParams,
) -> ArtifactView:
    if body.approved is not True:
        raise ApiError(422, "approval_required", "Invariant approval is required")
    unsupported = ApiError(422, "unsupported_invariant", "Unsupported invariant")
    if body.invariant_id not in TEMPLATES:  # unknown ids keep failing before 404
        raise unsupported
    now: datetime = request.app.state.clock.now()
    async with _sessionmaker(request)() as session, session.begin():
        trace_id = await _owned_trace(session, project_id, id)
        inc_inv = await _incident_invariant(session, project_id, id)
        if body.invariant_id != supported_invariant(inc_inv):
            raise unsupported
        completeness = await session.scalar(
            select(traces.c.completeness).where(
                traces.c.project_id == project_id, traces.c.id == trace_id
            )
        )
        evs = await get_timeline(session, project_id, trace_id)
        fx = derive_fixture(evs, completeness or "incomplete", body.invariant_id)
        if fx is None:
            raise ApiError(
                422, "insufficient_evidence", "Not enough evidence to build a fixture"
            )
        code = render(fx, body.invariant_id)
        row = (
            await session.execute(
                insert(test_artifacts)
                .values(
                    project_id=project_id,
                    incident_id=id,
                    adapter="checkout_v1",
                    invariant_id=body.invariant_id,
                    fixture=fx,
                    code=code,
                    test_hash=sha256(code.encode()),
                    fixture_hash=sha256(fixture_json(fx)),
                    created_at=now,
                )
                .returning(test_artifacts)
            )
        ).one()
    return _artifact_view(row)


@router.get("/tests/{id}/export")
async def export_test(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    project_id: Reader,
    _q: NoParams,
) -> Response:
    async with _sessionmaker(request)() as session:
        code = await session.scalar(
            select(test_artifacts.c.code).where(
                test_artifacts.c.project_id == project_id, test_artifacts.c.id == id
            )
        )
    if code is None:
        raise _not_found()
    name = f"test_checkout_v1_{id.hex[:8]}.py"
    return Response(
        content=code.encode(),
        media_type="text/x-python; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


async def run_variant(s: Settings, art: Any, variant: str) -> object | None:
    """Write one Job_Spec, wait for its Run_Result; None means INCONCLUSIVE."""
    job_id = uuid4().hex
    tmp = s.replay_inbox / f".{job_id}.tmp"
    job = s.replay_inbox / f"{job_id}.json"
    spec = {
        "adapter": "checkout_v1",
        "invariant": art.invariant_id,
        "variant": variant,
        "fixture": art.fixture,
        "test_hash": art.test_hash,
        "fixture_hash": art.fixture_hash,
    }
    try:
        try:
            tmp.write_bytes(json.dumps(spec).encode())
            os.replace(tmp, job)  # the sandbox never sees a partial file
        except OSError:
            return None  # Sandbox unavailable
        result = s.replay_outbox / f"{job_id}.json"
        deadline = time.monotonic() + RESULT_TIMEOUT_S
        while time.monotonic() < deadline:
            try:
                with result.open("rb") as f:
                    raw = f.read(MAX_RESULT_BYTES + 1)
            except OSError:
                await asyncio.sleep(POLL_S)
                continue
            if len(raw) > MAX_RESULT_BYTES:
                return None
            try:
                parsed: object = json.loads(raw)
            except (ValueError, RecursionError):
                return None
            return parsed
        return None
    finally:
        for p in (tmp, job):
            with suppress(OSError):
                p.unlink(missing_ok=True)


def _run_view(r: object, variant: str, outcome: str) -> dict[str, Any]:
    """RunView JSON from type-checked Run_Result fields; others become null."""
    d: dict[str, Any] = r if isinstance(r, dict) else {"variant": variant}

    def pick(k: str, t: type) -> Any:
        v = d.get(k)
        return v if type(v) is t else None

    cs = d.get("code_sha256")
    cs_ok = isinstance(cs, dict) and all(
        isinstance(k, str) and isinstance(v, str) for k, v in cs.items()
    )
    view = RunView.model_validate(
        {
            "variant": pick("variant", str),
            "status": pick("status", str) or "missing",
            "exit_code": pick("exit_code", int),
            "duration_ms": pick("duration_ms", int),
            "test_hash": pick("test_hash", str),
            "fixture_hash": pick("fixture_hash", str),
            "code_sha256": cs if cs_ok else None,
            "failing_line": pick("failing_line", str),
            "output": pick("output", str) or "",
            "outcome": outcome,
        }
    )
    return view.model_dump(mode="json")


@router.post("/tests/{id}/verify", status_code=201)
async def verify_test(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    project_id: Reader,
    _q: NoParams,
) -> VerificationView:
    state = request.app.state
    s: Settings = state.settings
    async with _sessionmaker(request)() as session:
        art = (
            await session.execute(
                select(test_artifacts).where(
                    test_artifacts.c.project_id == project_id,
                    test_artifacts.c.id == id,
                )
            )
        ).first()
        if art is None:
            raise _not_found()
        if not s.replay_enabled:
            raise ApiError(503, "replay_disabled", "Replay is disabled on this host")
        done = await session.scalar(
            select(func.count()).where(
                verifications.c.project_id == project_id,
                verifications.c.created_at > state.clock.now() - timedelta(hours=24),
            )
        )
    if (done or 0) >= VERIFY_DAILY_QUOTA:
        raise ApiError(429, "verification_quota", "Daily verification limit reached")
    lock: asyncio.Lock = state.replay_lock
    if lock.locked():
        raise ApiError(
            429,
            "replay_busy",
            "A verification is already running",
            headers={"Retry-After": "5"},
        )
    async with lock:  # no await between locked() and here, so no race in one loop
        started: datetime = state.clock.now()
        results = [await run_variant(s, art, v) for v in VARIANTS]  # buggy, fixed
        outcomes = [
            classify(r, v, art.test_hash, art.fixture_hash, art.invariant_id)
            for r, v in zip(results, VARIANTS, strict=True)
        ]
        finished: datetime = state.clock.now()
        (b, f), (rb, rf) = outcomes, results
        v = verdict(b, f, rb, rf, art.test_hash, art.fixture_hash)
        buggy_run, fixed_run = (
            _run_view(r, var, o)
            for r, var, o in zip(results, VARIANTS, outcomes, strict=True)
        )
        async with _sessionmaker(request)() as session, session.begin():
            row = (
                await session.execute(
                    insert(verifications)
                    .values(
                        project_id=project_id,
                        test_artifact_id=art.id,
                        verdict=v,
                        buggy_run=buggy_run,
                        fixed_run=fixed_run,
                        started_at=started,
                        finished_at=finished,
                        created_at=finished,
                    )
                    .returning(verifications)
                )
            ).one()
    return _verification_view(row, art)


def _latest(table: Any, project_id: UUID, column: Any, value: UUID) -> Any:
    return (
        select(table)
        .where(table.c.project_id == project_id, column == value)
        .order_by(table.c.created_at.desc(), table.c.id.desc())
        .limit(1)
    )


@router.get("/incidents/{id}/investigation")
async def get_investigation(
    request: Request,
    id: UUID,  # noqa: A002 - path name fixed by the API contract
    project_id: Reader,
    _q: NoParams,
) -> Investigation:
    async with _sessionmaker(request)() as session:
        await _owned_trace(session, project_id, id)
        inc_inv = await _incident_invariant(session, project_id, id)
        a = (
            await session.execute(
                _latest(analyses, project_id, analyses.c.incident_id, id)
            )
        ).first()
        t = (
            await session.execute(
                _latest(test_artifacts, project_id, test_artifacts.c.incident_id, id)
            )
        ).first()
        # Only a verification of the returned artifact, never an older one (Req 6.1).
        v = None
        if t is not None:
            v = (
                await session.execute(
                    _latest(
                        verifications,
                        project_id,
                        verifications.c.test_artifact_id,
                        t.id,
                    )
                )
            ).first()
    return Investigation(
        analysis=AnalysisView.model_validate(a, from_attributes=True) if a else None,
        test=_artifact_view(t) if t else None,
        verification=_verification_view(v, t) if v and t else None,
        replay_enabled=request.app.state.settings.replay_enabled,
        supported_invariant=supported_invariant(inc_inv),
    )


def _artifact_view(t: Any) -> ArtifactView:
    return ArtifactView(
        id=t.id,
        incident_id=t.incident_id,
        adapter=t.adapter,
        invariant_id=t.invariant_id,
        invariant_text=INVARIANT_TEXT[t.invariant_id],
        fixture=t.fixture,
        code=t.code,
        test_hash=t.test_hash,
        fixture_hash=t.fixture_hash,
        created_at=t.created_at,
    )


def _verification_view(v: Any, t: Any) -> VerificationView:
    return VerificationView(
        id=v.id,
        test_artifact_id=v.test_artifact_id,
        test_hash=t.test_hash,
        fixture_hash=t.fixture_hash,
        verdict=v.verdict,
        scope=SCOPE,
        buggy=RunView.model_validate(v.buggy_run),
        fixed=RunView.model_validate(v.fixed_run),
        started_at=v.started_at,
        finished_at=v.finished_at,
    )
