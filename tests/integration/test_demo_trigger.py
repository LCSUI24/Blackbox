"""Demo trigger outcomes through the real delivery path (CP-9).

The composed checkout-demo app runs `/demo/trigger`; the trigger's own
`blackbox.flush` pushes the events through the real SDK sender (started, not
drained by hand) to a uvicorn Collector backed by PostgreSQL.

**Property 9: CP-9 Demo Balance Outcomes**
**Validates: Requirements 16.3, 16.4, 16.5, 16.7, 16.8, 16.9, 16.10, 17.1, 17.5,
18.1, 18.3**
"""

from pathlib import Path
from typing import Any

import blackbox
import db
import httpx
import pytest
from app import compose, create_app
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncEngine

from tests.integration.conftest import READ_KEY, rows

# (scenario, variant) -> (http_status, balance_after, order_count), R16.8-16.10
OUTCOMES = {
    ("failure", "buggy"): (500, 350_000, 0),
    ("failure", "fixed"): (500, 500_000, 0),
    ("success", "buggy"): (200, 350_000, 1),
    ("success", "fixed"): (200, 350_000, 1),
    ("double_charge", "buggy"): (200, 200_000, 1),
    ("double_charge", "fixed"): (200, 350_000, 1),
}
# (scenario, variant) -> stored Result_Event (operation, result); failure has none
RESULTS = {
    ("success", "buggy"): [("invariant_check", "PASS")],
    ("success", "fixed"): [("invariant_check", "PASS")],
    ("double_charge", "buggy"): [("invariant_violation", "VIOLATED")],
    ("double_charge", "fixed"): [("invariant_check", "PASS")],
}
PLATFORM_TABLES = ("projects", "traces", "events", "incidents")


def _platform_dump(engine: AsyncEngine) -> list[str]:
    return sorted(
        r[0]
        for table in PLATFORM_TABLES
        for r in rows(engine, f"SELECT row_to_json(t)::text FROM {table} t")  # noqa: S608
    )


@pytest.mark.parametrize("repeat", range(5))
@pytest.mark.parametrize(("scenario", "variant"), list(OUTCOMES))
def test_demo_outcomes(
    sdk: Any,
    collector_url: str,
    db_engine: AsyncEngine,
    checkout_db: Path,
    scenario: str,
    variant: str,
    repeat: int,
) -> None:
    status, balance_after, order_count = OUTCOMES[(scenario, variant)]
    assert rows(db_engine, "SELECT id FROM traces") == []

    with TestClient(compose(create_app("buggy"))) as client:
        r = client.post(
            "/demo/trigger", json={"scenario": scenario, "variant": variant}
        )
        assert r.status_code == 200
        body = r.json()
        assert {
            k: body[k] for k in body if k not in ("trace_id", "session_user_id")
        } == {
            "http_status": status,
            "balance_before": 500_000,
            "balance_after": balance_after,
            "order_count": order_count,
        }
        user_id = body["session_user_id"]
        assert user_id != db.SEED_USER_ID
        assert db.read_balance(db.SEED_USER_ID) == 500_000
        assert db.count_orders(db.SEED_USER_ID) == 0

        # Delivered by the trigger's own flush through the started sender.
        assert blackbox.get_drop_count() == 0
        assert sdk.queue.drain() == []
        (trace,) = rows(db_engine, "SELECT id FROM traces")
        assert str(trace.id) == body["trace_id"]
        ends = rows(db_engine, "SELECT 1 FROM events WHERE type = 'request_end'")
        assert len(ends) == 1
        results = rows(
            db_engine,
            "SELECT operation, safe_payload->>'result' FROM events "
            "WHERE type = 'domain_event'",
        )
        assert [tuple(r) for r in results] == RESULTS.get((scenario, variant), [])

        api = httpx.Client(
            base_url=f"{collector_url}/api/v1",
            headers={"Authorization": f"Bearer {READ_KEY}"},
        )
        with api:
            summary = api.get(f"/traces/{trace.id}").json()
            assert (summary["completeness"], summary["anomalies"]) == ("complete", [])
            assert summary["status_code"] == status
            (snap,) = api.get(f"/traces/{trace.id}/state").json()["items"]
            assert (snap["pre"], snap["post"]) == (
                {"balance": 500_000, "order_count": 0},
                {"balance": balance_after, "order_count": order_count},
            )
            trigger = {
                ("failure", "buggy"): "http_5xx",
                ("failure", "fixed"): "http_5xx",
                ("double_charge", "buggy"): "invariant_violation",
            }.get((scenario, variant))
            if trigger is not None:
                incident = api.get(f"/incidents/{summary['incident_id']}").json()
                assert (incident["trigger"], incident["trace_id"]) == (
                    trigger,
                    body["trace_id"],
                )
            else:
                assert summary["incident_id"] is None
                assert rows(db_engine, "SELECT 1 FROM incidents") == []

        before = _platform_dump(db_engine)
        reset = client.post("/demo/reset", json={"session_user_id": user_id})
        assert reset.status_code == 204
        with pytest.raises(LookupError):
            db.read_balance(user_id)
        assert db.read_balance(db.SEED_USER_ID) == 500_000
        assert _platform_dump(db_engine) == before  # R18.3
