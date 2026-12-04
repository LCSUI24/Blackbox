"""replay-sandbox and api replay wiring in Compose (Req 3.1, 3.2, 5.5).

Rendered from `.env.example`, like test_compose.py, so real keys never reach
test output. `docker.sock` is covered by test_compose.py.
"""

import json
import subprocess  # noqa: S404 - fixed argv, no shell
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def services() -> dict[str, Any]:
    argv = ["docker", "compose", "--env-file", str(ROOT / ".env.example"), "config"]
    try:
        proc = subprocess.run(  # noqa: S603, S607 - fixed argv
            [*argv, "--format", "json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except FileNotFoundError:
        pytest.skip("Docker CLI not installed")
    if proc.returncode != 0:
        if "is not a docker command" in proc.stderr:
            pytest.skip("Docker Compose v2 plugin not installed")
        pytest.fail(f"docker compose config failed (exit {proc.returncode})")
    return dict(json.loads(proc.stdout)["services"])


def _mounts(svc: dict[str, Any]) -> dict[str, bool]:
    """target -> read_only, for named-volume mounts."""
    return {
        v["target"]: bool(v.get("read_only"))
        for v in svc.get("volumes") or []
        if v.get("type") == "volume"
    }


def test_sandbox_isolation(services: dict[str, Any]) -> None:
    sb = services["replay-sandbox"]
    assert sb["network_mode"] == "none"
    assert "networks" not in sb
    assert int(str(sb["user"]).split(":")[0]) >= 1000
    assert sb["read_only"] is True
    assert any(t.startswith("/tmp") for t in sb["tmpfs"])  # noqa: S108
    assert int(sb["mem_limit"]) <= 256 * 1024 * 1024
    assert float(sb["cpus"]) <= 0.5
    assert 0 < int(sb["pids_limit"]) <= 256
    assert sb["cap_drop"] == ["ALL"]
    assert "no-new-privileges:true" in sb["security_opt"]
    for key in ("environment", "env_file", "ports"):
        assert not sb.get(key), f"replay-sandbox must have no {key}"
    assert _mounts(sb) == {"/replay/inbox": True, "/replay/outbox": False}
    assert sb["command"] == [
        "python",
        "-m",
        "replay",
        "--require-isolation",
        "/replay/inbox",
        "/replay/outbox",
    ]


def test_api_replay_mounts_and_flag(services: dict[str, Any]) -> None:
    api = services["api"]
    assert _mounts(api) == {"/replay/inbox": False, "/replay/outbox": True}
    flag = str(api["environment"].get("BLACKBOX_REPLAY_ENABLED"))
    assert flag == "false", "hosted replay must stay off unless the env enables it"


def test_env_example_defaults_replay_off() -> None:
    lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    assert "BLACKBOX_REPLAY_ENABLED=false" in lines
    for var in ("BLACKBOX_LLM_BASE_URL", "BLACKBOX_LLM_API_KEY", "BLACKBOX_LLM_MODEL"):
        assert f"{var}=" in lines
