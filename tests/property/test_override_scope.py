import asyncio
import tempfile
from pathlib import Path

import db
import httpx
from app import create_app, variant_override
from failure import fail_order_insert, request_override
from hypothesis import given, settings
from hypothesis import strategies as st

AMOUNT = 150_000
SPECS = st.lists(
    st.tuples(
        st.sampled_from([True, False, None]), st.sampled_from(["buggy", "fixed"])
    ),
    min_size=1,
    max_size=8,
)


async def _one(
    client: httpx.AsyncClient, user_id: str, override: bool | None, variant: str
) -> int:
    # Runs in its own task, so these sets live in that task's context copy only.
    request_override.set(override)
    variant_override.set(variant)
    r = await client.post("/checkout", json={"user_id": user_id, "amount": AMOUNT})
    return r.status_code


async def _run(specs: list[tuple[bool | None, str]], users: list[str]) -> list[int]:
    transport = httpx.ASGITransport(app=create_app("buggy"))
    async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
        tasks = [
            asyncio.create_task(_one(client, u, o, v))
            for u, (o, v) in zip(users, specs, strict=True)
        ]
        return await asyncio.gather(*tasks)


# Property 10: CP-10 Failure Override Scope (prop_override_scoped)
# **Validates: Requirements 16.5, 17.1, 17.2, 17.3, 17.4, 17.5**
@settings(deadline=None)
@given(specs=SPECS, toggle=st.booleans())
def test_prop_override_scoped(
    specs: list[tuple[bool | None, str]], toggle: bool
) -> None:
    previous = db.db_path()
    with tempfile.TemporaryDirectory() as tmp:
        db.configure(Path(tmp) / "checkout.sqlite3")
        if toggle:
            fail_order_insert.enable()
        try:
            users = [
                db.seed_user(user_id=f"00000000-0000-0000-0000-{i + 2:012d}")
                for i in range(len(specs))
            ]
            statuses = asyncio.run(_run(specs, users))
            assert fail_order_insert.is_enabled() is toggle  # toggle unchanged
            for (override, variant), user, status in zip(
                specs, users, statuses, strict=True
            ):
                fails = override is True or (override is None and toggle)
                assert status == (500 if fails else 200)
                assert db.count_orders(user) == (0 if fails else 1)
                kept = fails and variant == "fixed"  # buggy keeps the debit
                assert db.read_balance(user) == (500_000 if kept else 350_000)
        finally:
            fail_order_insert.disable()
            db.configure(previous)
