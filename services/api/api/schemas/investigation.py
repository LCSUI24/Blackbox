"""Investigation API request and response schemas (incident-to-verification)."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, JsonValue, StringConstraints

Outcome = Literal["FAIL_EXPECTED", "PASS", "INCONCLUSIVE"]
SupportedInvariant = Literal["failed_checkout_keeps_balance", "checkout_debits_once"]


class AnalysisView(BaseModel):
    id: UUID
    incident_id: UUID
    root_cause: str
    evidence_event_ids: list[UUID]
    confidence: Literal["low", "medium", "high"]
    missing_context: list[str]
    suggested_fix: str
    source: Literal["llm", "rules"]
    llm_attempted: bool
    created_at: datetime


class ArtifactView(BaseModel):
    id: UUID
    incident_id: UUID
    adapter: Literal["checkout_v1"]
    invariant_id: SupportedInvariant
    invariant_text: str
    fixture: dict[str, int]
    code: str
    test_hash: str
    fixture_hash: str
    created_at: datetime


class RunView(BaseModel):
    variant: str | None
    status: str
    exit_code: int | None
    duration_ms: int | None
    test_hash: str | None
    fixture_hash: str | None
    code_sha256: dict[str, str] | None
    failing_line: str | None
    output: str
    outcome: Outcome


class VerificationView(BaseModel):
    id: UUID
    test_artifact_id: UUID
    test_hash: str
    fixture_hash: str
    verdict: Literal["VERIFIED", "NOT_VERIFIED", "INCONCLUSIVE"]
    scope: str
    buggy: RunView
    fixed: RunView
    started_at: datetime
    finished_at: datetime


class Investigation(BaseModel):
    analysis: AnalysisView | None
    test: ArtifactView | None
    verification: VerificationView | None
    replay_enabled: bool
    supported_invariant: SupportedInvariant | None


class GenerateTestBody(BaseModel):
    # `approved` takes any JSON so a non-true value is `approval_required`, not a
    # generic validation error (Req 2.2).
    model_config = ConfigDict(extra="forbid")

    invariant_id: Annotated[str, StringConstraints(max_length=128)]
    approved: JsonValue = None
