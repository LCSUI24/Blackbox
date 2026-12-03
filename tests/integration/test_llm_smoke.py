"""Optional real-provider smoke test (Req 7.8); skipped unless BLACKBOX_LLM_* set."""

import asyncio
from types import SimpleNamespace
from uuid import UUID

import pytest
from api.analysis import build_messages, call_model
from api.config import Settings

_s = Settings()
_key = _s.llm_api_key.get_secret_value() if _s.llm_api_key else ""

pytestmark = pytest.mark.skipif(
    not (_s.llm_base_url and _key and _s.llm_model),
    reason="BLACKBOX_LLM_BASE_URL, BLACKBOX_LLM_API_KEY and BLACKBOX_LLM_MODEL unset",
)


def test_real_provider_returns_valid_analysis() -> None:
    snap = SimpleNamespace(
        event_id=UUID(int=1),
        sequence=1,
        type="state_snapshot",
        operation="checkout",
        safe_payload={
            "pre": {"balance": 500_000, "order_count": 0},
            "post": {"balance": 350_000, "order_count": 0},
        },
    )
    end = SimpleNamespace(
        event_id=UUID(int=2),
        sequence=2,
        type="request_end",
        operation="POST /checkout",
        safe_payload={"route": "/checkout", "status_code": 500},
    )
    messages, ids, _ = build_messages([snap, end])
    assert _s.llm_base_url and _s.llm_model
    result = asyncio.run(call_model(_s.llm_base_url, _key, _s.llm_model, messages, ids))
    assert result is not None, "provider reply was rejected or the call failed"
    assert result["source"] == "llm"
    assert set(result["evidence_event_ids"]) <= ids
