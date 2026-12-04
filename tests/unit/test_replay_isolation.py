"""Fail-closed sandbox isolation check before replay jobs run (production QA).

Coolify injected project-wide credentials into replay-sandbox. The runner started with
--require-isolation must refuse every job when that happens, and must say which checks
failed by name only, never by value.
"""

import json
from pathlib import Path
from typing import Any

import pytest
import replay
from api import checkout_v1 as c

CLEAN_ENV = {n: "x" for n in replay.IMAGE_ENV} | {"PATH": "/usr/local/bin:/usr/bin"}
CLEAN_MOUNTS = [
    *replay.MOUNTS,
    "/proc",
    "/proc/sys",
    "/sys",
    "/sys/fs/cgroup",
    "/dev/shm",  # noqa: S108 - a path to compare
    "/dev",
]
SECRET = "SEEDED-SECRET-9"  # noqa: S105 - planted fake


@pytest.fixture
def app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "app.py").write_text("x")
    # The real sandbox root is read-only; model that for the clean case.
    monkeypatch.setattr(replay.os, "access", lambda p, mode: False)
    return tmp_path


def check(app: Path, **over: Any) -> list[str]:
    args: dict[str, Any] = {
        "env": CLEAN_ENV,
        "mounts": CLEAN_MOUNTS,
        "ifaces": ["lo"],
        "uid": 10001,
    }
    return replay.isolation_problems(**(args | over), app=app)


def test_clean_sandbox_passes(app: Path) -> None:
    assert check(app) == []


@pytest.mark.parametrize(
    "name",
    [
        "BLACKBOX_LLM_API_KEY",
        "BLACKBOX_DB_PASSWORD",
        "BLACKBOX_DATABASE_URL",
        "BLACKBOX_BOOTSTRAP_PROJECT_KEY",
        "BLACKBOX_BOOTSTRAP_READ_KEY",
        "SDK_PROJECT_KEY",
        "DASHBOARD_API_READ_KEY",
        "SOMETHING_NEW",  # unknown names fail too: allowlist, not denylist
    ],
)
def test_any_injected_variable_fails(app: Path, name: str) -> None:
    problems = check(app, env=CLEAN_ENV | {name: SECRET})
    assert f"env:{name}" in problems
    assert all(SECRET not in p for p in problems)


@pytest.mark.parametrize(
    "value",
    [
        "bbk_" + "a" * 43,
        "bbr_" + "b" * 43,
        "postgresql+asyncpg://u:p@db:5432/x",
        "sk-" + "c" * 20,
    ],
)
def test_credential_value_in_allowed_name_fails(app: Path, value: str) -> None:
    problems = check(app, env=CLEAN_ENV | {"HOME": value})
    assert problems == ["env-value:HOME"]


def test_extra_mount_network_root_and_secret_files_fail(app: Path) -> None:
    (app / ".env").write_text("X=1")
    problems = check(
        app, mounts=[*CLEAN_MOUNTS, "/run/secrets/db"], ifaces=["lo", "eth0"], uid=0
    )
    assert "mount:/run/secrets/db" in problems
    lookalike = check(app, mounts=[*CLEAN_MOUNTS, "/procfs-lookalike", "/devdata"])
    assert [p for p in lookalike if p.startswith("mount:")] == [
        "mount:/devdata",
        "mount:/procfs-lookalike",
    ]
    assert "network:eth0,lo" in problems
    assert "user:root-or-unknown" in problems
    assert "file:.env" in problems


def test_unreadable_state_fails_closed(
    app: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(replay, "_mount_targets", lambda: None)
    monkeypatch.setattr(replay, "_ifaces", lambda: None)
    problems = replay.isolation_problems(env=CLEAN_ENV, uid=10001, app=app)
    assert {"mounts:unreadable", "network:unreadable"} <= set(problems)


def test_writable_app_fails(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text("x")
    problems = replay.isolation_problems(
        env=CLEAN_ENV, mounts=CLEAN_MOUNTS, ifaces=["lo"], uid=10001, app=tmp_path
    )
    assert "fs:app-writable" in problems


def _job() -> bytes:
    f = {"initial_balance": 500000, "amount": 150000, "initial_orders": 0}
    return json.dumps(
        {
            "adapter": "checkout_v1",
            "invariant": c.INVARIANT,
            "variant": "buggy",
            "fixture": f,
            "test_hash": c.sha256(c.render(f).encode()),
            "fixture_hash": c.sha256(c.fixture_json(f)),
        }
    ).encode()


def test_required_isolation_refuses_jobs_without_running(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox, outbox = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    outbox.mkdir()
    name = "a" * 32 + ".json"
    (inbox / name).write_bytes(_job())
    monkeypatch.setattr(
        replay, "isolation_problems", lambda: ["env:BLACKBOX_LLM_API_KEY"]
    )
    monkeypatch.setattr(replay, "run_job", lambda raw: pytest.fail("job must not run"))
    replay.run_pass(inbox, outbox, require_isolation=True)
    res = json.loads((outbox / name).read_text())
    assert res["status"] == "isolation_failed"
    assert "BLACKBOX_LLM_API_KEY" in res["output"]
    j = json.loads(_job())
    assert c.classify(res, "buggy", j["test_hash"], j["fixture_hash"]) == "INCONCLUSIVE"


def test_required_isolation_runs_jobs_when_clean(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inbox, outbox = tmp_path / "in", tmp_path / "out"
    inbox.mkdir()
    outbox.mkdir()
    name = "b" * 32 + ".json"
    (inbox / name).write_bytes(_job())
    monkeypatch.setattr(replay, "isolation_problems", lambda: [])
    monkeypatch.setattr(replay, "run_job", lambda raw: replay._result("ran"))
    replay.run_pass(inbox, outbox, require_isolation=True)
    assert json.loads((outbox / name).read_text())["status"] == "ran"
