"""Pre-release: replay-sandbox isolation in the running Compose stack (Req 3.1, 3.2).

Runs `docker compose exec -T replay-sandbox ...`; skipped unless the stack is up.
Checks print only names, classes and hashes, never environment values.
"""

import json
import subprocess  # noqa: S404 - fixed argv, no shell
from pathlib import Path

import pytest
from api import checkout_v1 as c

ROOT = Path(__file__).resolve().parents[2]
DEMO = ROOT / "examples" / "checkout-demo"


def _compose(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(  # noqa: S603 - fixed argv
            ["docker", "compose", *args],  # noqa: S607 - docker on PATH
            cwd=ROOT,
            input=stdin,
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
    except FileNotFoundError:
        pytest.skip("Docker CLI not installed")


@pytest.fixture(scope="module", autouse=True)
def _stack_running() -> None:
    ps = _compose("ps", "--status", "running", "--services")
    if ps.returncode != 0 or "replay-sandbox" not in ps.stdout.split():
        pytest.skip("Compose stack with replay-sandbox is not running")


def _py(script: str) -> subprocess.CompletedProcess[str]:
    return _compose("exec", "-T", "replay-sandbox", "python", "-", stdin=script)


CONNECT = """
import socket
for host, port in (("api", 8000), ("1.1.1.1", 53)):
    try:
        socket.create_connection((host, port), timeout=3).close()
        print(host, "CONNECTED")
    except OSError as exc:
        print(host, "blocked", type(exc).__name__)
"""


def test_no_network() -> None:
    r = _py(CONNECT)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "CONNECTED" not in r.stdout
    assert r.stdout.count("blocked") == 2


def test_no_platform_env() -> None:
    r = _py("import os\nprint('\\n'.join(os.environ))")  # names only
    assert r.returncode == 0, r.stderr[-2000:]
    names = r.stdout.split()
    leaked = [n for n in names if n.startswith(("BLACKBOX_", "SDK_", "POSTGRES_"))]
    assert leaked == []


def test_non_root() -> None:
    r = _compose("exec", "-T", "replay-sandbox", "id", "-u")
    assert r.returncode == 0, r.stderr[-2000:]
    assert int(r.stdout.strip()) >= 1000


def test_no_docker_socket_and_read_only_app() -> None:
    script = """
import os
print("sock", os.path.exists("/var/run/docker.sock"))
try:
    open("/app/write-probe", "w").close()
    print("app WRITABLE")
except OSError as exc:
    print("app blocked", type(exc).__name__)
"""
    r = _py(script)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "sock False" in r.stdout
    assert "app blocked" in r.stdout


def test_image_contents() -> None:
    script = """
import os, pytest
for p in ("testing.py", "buggy/service.py", "fixed/service.py", "api/checkout_v1.py"):
    print(p, os.path.isfile(os.path.join("/app", p)))
"""
    r = _py(script)
    assert r.returncode == 0, r.stderr[-2000:]
    assert "False" not in r.stdout
    assert r.stdout.count("True") == 4


SELF_CHECK = """
import json, pathlib, subprocess, sys, tempfile
from api import checkout_v1 as c
inv = sys.argv[1] if len(sys.argv) > 1 else c.INVARIANT
f = {"initial_balance": 500000, "amount": 150000, "initial_orders": 0}
job = {"adapter": "checkout_v1", "invariant": inv, "variant": "buggy",
       "fixture": f, "test_hash": c.sha256(c.render(f, inv).encode()),
       "fixture_hash": c.sha256(c.fixture_json(f))}
root = pathlib.Path(tempfile.mkdtemp())
inbox, outbox = root / "in", root / "out"
inbox.mkdir(); outbox.mkdir()
name = "0" * 32 + ".json"
(inbox / name).write_text(json.dumps(job))
subprocess.run([sys.executable, "-m", "replay", "--once", str(inbox), str(outbox)],
               check=True)
print(json.dumps({"job": job, "result": json.loads((outbox / name).read_text())}))
"""


def test_replay_self_check() -> None:
    r = _py(SELF_CHECK)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    job, res = out["job"], out["result"]
    assert res["status"] == "ran"
    expected = {
        v: c.sha256((DEMO / v / "service.py").read_bytes()) for v in ("buggy", "fixed")
    }
    assert res["code_sha256"] == expected, "image code differs from the repo"
    host_hash = c.sha256(c.render(job["fixture"]).encode())
    assert job["test_hash"] == host_hash, "image template differs from the repo"
    outcome = c.classify(res, "buggy", job["test_hash"], job["fixture_hash"])
    assert outcome == "FAIL_EXPECTED"


def test_replay_self_check_debit() -> None:
    inv = c.DEBIT_INVARIANT
    r = _compose("exec", "-T", "replay-sandbox", "python", "-", inv, stdin=SELF_CHECK)
    assert r.returncode == 0, r.stderr[-2000:]
    out = json.loads(r.stdout.strip().splitlines()[-1])
    job, res = out["job"], out["result"]
    assert job["invariant"] == inv
    assert res["status"] == "ran"
    expected = {
        v: c.sha256((DEMO / v / "service.py").read_bytes()) for v in ("buggy", "fixed")
    }
    assert res["code_sha256"] == expected, "image code differs from the repo"
    host_hash = c.sha256(c.render(job["fixture"], inv).encode())
    assert job["test_hash"] == host_hash == res["test_hash"], "template differs"
    assert res["failing_line"] == c.DEBIT_LINE, res["output"]
    outcome = c.classify(res, "buggy", host_hash, job["fixture_hash"], inv)
    assert outcome == "FAIL_EXPECTED"
