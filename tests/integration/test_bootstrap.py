"""Bootstrap project provisioning and key tooling (R11.10, R11.11, R11.12)."""

import asyncio
import hashlib
import json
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
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncEngine

TEST_KEY = "bbk_test_0000000000000000000000000000000000000000000"
OTHER_KEY = "bbk_test_1111111111111111111111111111111111111111111"
READ_KEY = "bbr_test_0000000000000000000000000000000000000000000"
OTHER_READ_KEY = "bbr_test_1111111111111111111111111111111111111111111"
KEY_RE = re.compile(r"^bbk_[A-Za-z0-9_-]{43}$")


@pytest.fixture
def boot_env(db_url: str, monkeypatch: pytest.MonkeyPatch) -> pytest.MonkeyPatch:
    monkeypatch.setenv("BLACKBOX_DATABASE_URL", db_url)
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_NAME", "demo")
    monkeypatch.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", TEST_KEY)
    monkeypatch.delenv("BLACKBOX_BOOTSTRAP_READ_KEY", raising=False)
    monkeypatch.delenv("BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO", raising=False)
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
    assert bad not in caplog.text and hash_key(bad) not in caplog.text
    assert bad not in str(exc.value)
    assert _project_rows(db_engine) == []


def test_bootstrap_new_key_same_name_refuses_start(
    db_engine: AsyncEngine, boot_env: pytest.MonkeyPatch
) -> None:
    # name is UNIQUE and the upsert targets key_hash, so a new ingestion key under an
    # existing name refuses startup with a generic message (by design, not rotation).
    _start()
    boot_env.setenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY", OTHER_KEY)
    with pytest.raises(BootstrapError) as exc:
        _start()
    assert str(exc.value) == "bootstrap project conflicts with an existing project"
    # What a crash log would show: the full formatted traceback (DB error suppressed).
    msg = "".join(traceback.format_exception(exc.value))
    assert OTHER_KEY not in msg and hash_key(OTHER_KEY) not in msg
    rows = _project_rows(db_engine)
    assert len(rows) == 1 and hash_key(TEST_KEY) in rows[0]


def _project(engine: AsyncEngine) -> dict[str, object]:
    rows = _project_rows(engine)
    assert len(rows) == 1
    project: dict[str, object] = json.loads(rows[0])
    return project


def test_bootstrap_read_key_upsert_and_rotation(
    db_engine: AsyncEngine, boot_env: pytest.MonkeyPatch
) -> None:
    _start()
    assert _project(db_engine)["read_key_hash"] is None
    boot_env.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", READ_KEY)
    _start()
    first = _project(db_engine)
    _start()
    assert _project(db_engine) == first
    assert first["read_key_hash"] == hash_key(READ_KEY)
    assert READ_KEY not in json.dumps(first)
    boot_env.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", OTHER_READ_KEY)
    _start()
    rotated = _project(db_engine)
    assert rotated["id"] == first["id"]
    assert rotated["read_key_hash"] == hash_key(OTHER_READ_KEY)
    assert rotated["key_hash"] == hash_key(TEST_KEY)


def test_bootstrap_is_demo_follows_env(
    db_engine: AsyncEngine, boot_env: pytest.MonkeyPatch
) -> None:
    _start()
    assert _project(db_engine)["is_demo"] is False
    boot_env.setenv("BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO", "true")
    _start()
    assert _project(db_engine)["is_demo"] is True
    boot_env.delenv("BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO")
    _start()
    assert _project(db_engine)["is_demo"] is False


@pytest.mark.parametrize(
    ("read_key", "project_key_set"),
    [
        ("SEEDED-SECRET-2", True),  # no bbr_ prefix
        (READ_KEY, False),  # project key unset
        # Equal to the project key: it then starts with bbk_, so the prefix check
        # fires first; the equality check is backed by ck_projects_keys_differ.
        (TEST_KEY, True),
    ],
)
def test_bootstrap_read_key_refusals(
    db_engine: AsyncEngine,
    boot_env: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    read_key: str,
    project_key_set: bool,
) -> None:
    boot_env.setenv("BLACKBOX_BOOTSTRAP_READ_KEY", read_key)
    if not project_key_set:
        boot_env.delenv("BLACKBOX_BOOTSTRAP_PROJECT_KEY")
    with caplog.at_level(logging.ERROR), pytest.raises(BootstrapError) as exc:
        _start()
    assert "BLACKBOX_BOOTSTRAP_READ_KEY" in caplog.text
    for secret in (read_key, hash_key(read_key), TEST_KEY, hash_key(TEST_KEY)):
        assert secret not in caplog.text
        assert secret not in "".join(traceback.format_exception(exc.value))
    assert _project_rows(db_engine) == []


def test_db_rejects_equal_key_hashes(db_engine: AsyncEngine) -> None:
    async def insert() -> None:
        async with db_engine.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO projects (id, name, key_hash, read_key_hash) "
                    "VALUES (gen_random_uuid(), 'x', :h, :h)"
                ),
                {"h": hash_key(TEST_KEY)},
            )

    with pytest.raises(IntegrityError, match="ck_projects_keys_differ"):
        asyncio.run(insert())
    assert _project_rows(db_engine) == []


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
