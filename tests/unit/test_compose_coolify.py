"""docker-compose.coolify.yml: per-service credential scoping for Coolify Raw Compose.

Rendered from `.env.example` plus placeholder volume names, so no real value enters test
output. Assertions compare variable names and booleans only.
"""

import json
import re
import subprocess  # noqa: S404 - fixed argv, no shell
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
SECRETS = {
    "BLACKBOX_LLM_API_KEY",
    "BLACKBOX_DB_PASSWORD",
    "BLACKBOX_DATABASE_URL",
    "BLACKBOX_BOOTSTRAP_PROJECT_KEY",
    "BLACKBOX_BOOTSTRAP_READ_KEY",
    "SDK_PROJECT_KEY",
    "DASHBOARD_API_READ_KEY",
}


@pytest.fixture(scope="module")
def cfg(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    env = tmp_path_factory.mktemp("coolify") / "coolify.env"
    env.write_text((ROOT / ".env.example").read_text(encoding="utf-8"))
    argv = [
        "docker",
        "compose",
        "--env-file",
        str(env),
        "-f",
        str(ROOT / "docker-compose.coolify.yml"),
    ]
    try:
        proc = subprocess.run(  # noqa: S603, S607 - fixed argv
            [*argv, "config", "--format", "json"],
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
    return dict(json.loads(proc.stdout))


def _env_names(svc: dict[str, Any]) -> set[str]:
    return set((svc.get("environment") or {}).keys())


def test_sandbox_gets_no_environment_or_env_file(cfg: dict[str, Any]) -> None:
    sb = cfg["services"]["replay-sandbox"]
    assert not sb.get("environment") and not sb.get("env_file")
    assert sb["network_mode"] == "none" and sb["read_only"] is True
    assert sb["command"][-3:] == [
        "--require-isolation",
        "/replay/inbox",
        "/replay/outbox",
    ]
    assert not (sb.get("build") or {}).get("args"), (
        "no build args reach the sandbox image"
    )


def test_no_service_uses_env_file(cfg: dict[str, Any]) -> None:
    assert [n for n, s in cfg["services"].items() if s.get("env_file")] == []


def test_each_secret_reaches_only_its_service(cfg: dict[str, Any]) -> None:
    holders = {
        secret: sorted(n for n, s in cfg["services"].items() if secret in _env_names(s))
        for secret in SECRETS
    }
    # The DB password is interpolated into db's POSTGRES_PASSWORD, never passed by name.
    assert holders == {
        "BLACKBOX_LLM_API_KEY": ["api"],
        "BLACKBOX_DB_PASSWORD": [],
        "BLACKBOX_DATABASE_URL": ["api"],
        "BLACKBOX_BOOTSTRAP_PROJECT_KEY": ["api"],
        "BLACKBOX_BOOTSTRAP_READ_KEY": ["api"],
        "SDK_PROJECT_KEY": ["checkout-demo"],
        "DASHBOARD_API_READ_KEY": ["dashboard"],
    }
    assert "POSTGRES_PASSWORD" in _env_names(cfg["services"]["db"])


def test_only_dashboard_on_proxy_and_nothing_published(cfg: dict[str, Any]) -> None:
    services = cfg["services"]
    assert [n for n, s in services.items() if s.get("ports")] == []
    on_proxy = sorted(
        n for n, s in services.items() if "proxy" in (s.get("networks") or {})
    )
    assert on_proxy == ["dashboard"]
    assert cfg["networks"]["proxy"]["external"] is True
    assert cfg["networks"]["internal"]["internal"] is True
    assert set(services["db"]["networks"]) == {"internal"}
    assert set(services["checkout-demo"]["networks"]) == {"internal"}


def test_traefik_routes_domain_to_dashboard_3000(cfg: dict[str, Any]) -> None:
    labels = cfg["services"]["dashboard"]["labels"]
    assert (
        labels["traefik.http.services.blackbox-dashboard.loadbalancer.server.port"]
        == "3000"
    )
    assert (
        labels["traefik.http.routers.blackbox-https.rule"]
        == "Host(`blackbox.ello.my.id`)"
    )
    assert labels["traefik.http.routers.blackbox-https.tls"] == "true"
    others = [
        n for n, s in cfg["services"].items() if n != "dashboard" and s.get("labels")
    ]
    assert others == []


def test_replay_off_and_volumes_reused(cfg: dict[str, Any]) -> None:
    assert cfg["services"]["api"]["environment"]["BLACKBOX_REPLAY_ENABLED"] == "false"
    prefix = "sonqvm6q9zegcsfaxfznceg5_"
    assert {k: (v["name"], v["external"]) for k, v in cfg["volumes"].items()} == {
        "db-data": (prefix + "db-data", True),
        "replay-inbox": (prefix + "replay-inbox", True),
        "replay-outbox": (prefix + "replay-outbox", True),
    }


def test_external_names_are_literal() -> None:
    # Coolify Raw Compose rejects interpolated names on external volumes/networks.
    text = (ROOT / "docker-compose.coolify.yml").read_text(encoding="utf-8")
    assert "${" not in text[text.index("\nnetworks:\n") :]
    assert "- traefik.docker.network=coolify\n" in text


def test_proxy_network_and_trust_proxy(cfg: dict[str, Any]) -> None:
    assert cfg["networks"]["proxy"]["name"] == "coolify"
    dash = cfg["services"]["dashboard"]
    assert dash["labels"]["traefik.docker.network"] == "coolify"
    # Configurable, default false; set DASHBOARD_TRUST_PROXY=true in Coolify.
    assert dash["environment"]["DASHBOARD_TRUST_PROXY"] == "false"


def test_dockerfiles_take_no_build_args_or_secret_env() -> None:
    for df in (
        "services/api/Dockerfile",
        "examples/checkout-demo/Dockerfile",
        "apps/dashboard/Dockerfile",
    ):
        text = (ROOT / df).read_text(encoding="utf-8")
        assert not re.search(r"^\s*ARG\b", text, re.MULTILINE), df
        env_lines = re.findall(r"^\s*ENV\s+(.*)$", text, re.MULTILINE)
        assert not any(
            re.search(r"KEY|PASSWORD|SECRET|TOKEN|DATABASE_URL", ln) for ln in env_lines
        ), df


def test_build_context_ignores_env_files() -> None:
    lines = (ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
    assert {".env", "**/.env", "**/.env.*"} <= set(lines)
