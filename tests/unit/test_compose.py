"""Compose wiring and .env.example (Req 20.1, 20.2, 20.3, 20.5, 20.6).

Config is rendered from `.env.example` only, so the real `.env` never enters
test output. Assertions reduce values to booleans first so a failure never
prints environment values (some of which are keys).
"""

import json
import re
import subprocess  # noqa: S404 - fixed argv, no shell
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
ENV_EXAMPLE = ROOT / ".env.example"
REQ_20_3_VARS = (
    "BLACKBOX_BOOTSTRAP_READ_KEY",
    "BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO",
    "DASHBOARD_MODE",
    "DASHBOARD_API_URL",
    "DASHBOARD_API_READ_KEY",
    "DASHBOARD_DEMO_URL",
    "DASHBOARD_DEMO_RATE_LIMIT_PER_HOUR",
    "DASHBOARD_TRUST_PROXY",
    "CHECKOUT_DEMO_ENABLED",
)


def _render(*files: str) -> dict[str, Any]:
    argv = ["docker", "compose", "--env-file", str(ENV_EXAMPLE)]
    argv += [a for f in files for a in ("-f", str(ROOT / f))]
    argv.append("config")
    # Bare name, not shutil.which: on Windows, which() can return Docker's
    # extensionless shell script instead of docker.exe.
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
        # Compose v2 plugin missing is an environment gap, not a config bug.
        if "is not a docker command" in proc.stderr:
            pytest.skip("Docker Compose v2 plugin not installed")
        pytest.fail(f"docker compose config failed (exit {proc.returncode})")
    return dict(json.loads(proc.stdout)["services"])


@pytest.fixture(scope="module")
def services() -> dict[str, Any]:
    """Production config: docker-compose.yml alone, as Coolify deploys it."""
    return _render("docker-compose.yml")


@pytest.fixture(scope="module")
def local_services() -> dict[str, Any]:
    """Local development: the explicit loopback-only override on top."""
    return _render("docker-compose.yml", "docker-compose.local.yml")


def _env(svc: dict[str, Any]) -> dict[str, str]:
    return {k: str(v) for k, v in (svc.get("environment") or {}).items()}


def test_production_publishes_no_host_port(services: dict[str, Any]) -> None:
    published = sorted(name for name, svc in services.items() if svc.get("ports"))
    assert published == [], "production services must publish no host port"


def test_dashboard_port_networks_and_mode(services: dict[str, Any]) -> None:
    dash = services["dashboard"]
    assert [str(p) for p in dash.get("expose", [])] == ["3000"]
    assert set(dash["networks"]) == {"internal", "public"}
    ok = _env(dash).get("DASHBOARD_MODE") == "public-demo"
    assert ok, "dashboard DASHBOARD_MODE must be public-demo"


def test_checkout_demo_internal_only(services: dict[str, Any]) -> None:
    demo = services["checkout-demo"]
    assert not demo.get("ports"), "checkout-demo must publish no port"
    assert set(demo["networks"]) == {"internal"}
    ok = _env(demo).get("CHECKOUT_DEMO_ENABLED") == "true"
    assert ok, "checkout-demo CHECKOUT_DEMO_ENABLED must be true"


def test_api_bootstraps_demo_project(services: dict[str, Any]) -> None:
    env = _env(services["api"])
    ok_name = env.get("BLACKBOX_BOOTSTRAP_PROJECT_NAME") == "blackbox-demo"
    assert ok_name, "api BLACKBOX_BOOTSTRAP_PROJECT_NAME must be blackbox-demo"
    ok_demo = env.get("BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO") == "true"
    assert ok_demo, "api BLACKBOX_BOOTSTRAP_PROJECT_IS_DEMO must be true"


def test_no_docker_socket_mounted(services: dict[str, Any]) -> None:
    offenders = [
        name
        for name, svc in services.items()
        for vol in svc.get("volumes") or []
        if "docker.sock" in json.dumps(vol)
    ]
    assert offenders == []


def test_env_example_lists_req_20_3_vars() -> None:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    missing = [
        var
        for var in REQ_20_3_VARS
        if not re.search(rf"^{var}=\S+", text, flags=re.MULTILINE)
    ]
    assert missing == []


def test_local_override_binds_loopback_only(local_services: dict[str, Any]) -> None:
    ports = {
        name: {
            (p.get("host_ip"), str(p.get("published")), int(p["target"]))
            for p in svc["ports"]
        }
        for name, svc in local_services.items()
        if svc.get("ports")
    }
    assert ports == {
        "api": {("127.0.0.1", "8000", 8000)},
        "dashboard": {("127.0.0.1", "3000", 3000)},
    }


def test_db_internal_only(services: dict[str, Any]) -> None:
    assert set(services["db"]["networks"]) == {"internal"}
