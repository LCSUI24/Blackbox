"""Bootstrap project provisioning and key tooling (R11.10, R11.11, R11.12)."""

import asyncio
import hashlib
import logging
import re
import subprocess
import sys
import traceback

import pytest
from api.bootstrap import BootstrapError
from api.keys import hash_key, new_key
from api.main import create_app
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

TEST_KEY = "bbk_test_0000000000000000000000000000000000000000000"
OTHER_KEY = "bbk_test_1111111111111111111111111111111111111111111"
KEY_RE = re.compile(r"^bbk_[A-Za-z0-9_-]{43}$")


@pytest.fixture
def boot_env(db_url: str, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", TEST_KEY)
    return monkeypatch


def _start() -> None:
    with TestClient(create_app()):
        pass


def _project_rows(engine: AsyncEngine) -> list[str]:
    async def q() -> list[str]:
        async with engine.connect() as conn:
            res = await conn.execute(
                text("SELECT row_to_json(p)::text FROM projects p")
            )
            return list(res.scalars())

    return asyncio.run(q())


def test_bootstrap_upsert(db_engine: AsyncEngine, boot_env: pytest.MonkeyPatch) -> None:
    _start()
    _start()
    rows = _project_rows(db_engine)
    assert len(rows) == 1
    assert hash_key(TEST_KEY) in rows[0]
    assert TEST_KEY not in rows[0]


def test_bootstrap_bad_prefix(
    db_engine: AsyncEngine,
    boot_env: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad = "SEEDED-SECRET-1"
    boot_env.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", bad)
    with caplog.at_level(logging.ERROR), pytest.raises(BootstrapError) as exc:
        _start()
    assert "BLACKBOX_BOOTSTRAP_PROJECT_KEY" in caplog.text
    assert bad not in caplog.text
    assert bad not in str(exc.value)
    assert _project_rows(db_engine) == []


def test_bootstrap_new_key_same_name_refuses_start(
    db_engine: AsyncEngine, boot_env: pytest.MonkeyPatch
) -> None:
    # Observed behavior: name is UNIQUE and the upsert targets key_hash, so rotating
    # the key under an existing name fails startup instead of replacing the key.
    _start()
    boot_env.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", OTHER_KEY)
    with pytest.raises(BootstrapError) as exc:
        _start()
    # What a crash log would show: the full formatted traceback (DB error suppressed).
    msg = "".join(traceback.format_exception(exc.value))
    assert OTHER_KEY not in msg and hash_key(OTHER_KEY) not in msg
    rows = _project_rows(db_engine)
    assert len(rows) == 1 and hash_key(TEST_KEY) in rows[0]


def test_new_key_format_and_hash() -> None:
    keys = {new_key() for _ in range(20)}
    assert len(keys) == 20
    assert all(KEY_RE.match(k) for k in keys)
    h = hash_key(TEST_KEY)
    assert h == hash_key(TEST_KEY) == hashlib.sha256(TEST_KEY.encode()).hexdigest()
    assert re.fullmatch(r"[0-9a-f]{64}", h)


def test_keys_cli_prints_one_key() -> None:
    out = subprocess.run(  # noqa: S603 - fixed argv, our own interpreter
        [sys.executable, "-m", "api.keys", "new"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    ).stdout
    lines = out.splitlines()
    assert len(lines) == 1
    assert KEY_RE.match(lines[0])
