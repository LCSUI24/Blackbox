"""Replay sandbox loop: `python -m replay [--once] INBOX OUTBOX` (Req 3.3 to 3.6).

Inbox files are data only: the test is re-rendered from the bundled template.
"""

import argparse
import json
import os
import re
import shutil
import socket
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
import tempfile
import time
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from api import checkout_v1 as c

DEMO_DIR = Path(__file__).resolve().parent
JOB_NAME = re.compile(r"[0-9a-f]{32}\.json")
RUN_TIMEOUT_S = 30

# Environment names the image itself sets (python:3.12-slim and our Dockerfile).
# Any other name came from the deployment (e.g. a platform-wide env_file).
IMAGE_ENV = frozenset(
    {
        "GPG_KEY",  # python base image: public release-signing key fingerprint
        "HOME",
        "HOSTNAME",
        "LANG",
        "PATH",
        "PIP_NO_CACHE_DIR",
        "PYTHONDONTWRITEBYTECODE",
        "PYTHONUNBUFFERED",
        "PYTHON_SHA256",
        "PYTHON_VERSION",
    }
)
SECRET_VALUE = re.compile(
    r"bb[kr]_|sk-[A-Za-z0-9]|postgres(ql)?(\+\w+)?://|://[^/\s:@]+:[^/\s@]+@"
)
# Mount targets of the sandbox spec; /proc, /sys and /dev submounts are kernel ones.
MOUNTS = frozenset(
    {
        "/",
        "/tmp",  # noqa: S108 - a path to compare, not a file to open
        "/replay/inbox",
        "/replay/outbox",
        "/etc/hostname",
        "/etc/hosts",
        "/etc/resolv.conf",
    }
)
SECRET_FILE = re.compile(r"(\.env.*|.*\.pem|.*\.key|id_rsa.*|credentials.*)")


def _mount_targets() -> list[str] | None:
    try:
        lines = Path("/proc/self/mounts").read_text(encoding="utf-8").splitlines()
    except OSError:
        return None
    return [ln.split()[1] for ln in lines if len(ln.split()) > 1]


def _ifaces() -> list[str] | None:
    try:
        return [name for _, name in socket.if_nameindex()]
    except (AttributeError, OSError):
        return None


def isolation_problems(
    env: Mapping[str, str] | None = None,
    mounts: Iterable[str] | None = None,
    ifaces: Iterable[str] | None = None,
    uid: int | None = None,
    app: Path = DEMO_DIR,
) -> list[str]:
    """Names of failed sandbox isolation checks; [] = isolated. Never returns values.

    Fail-closed: anything unreadable counts as a failure.
    """
    env = os.environ if env is None else env
    mounts = _mount_targets() if mounts is None else list(mounts)
    ifaces = _ifaces() if ifaces is None else list(ifaces)
    uid = os.getuid() if uid is None and hasattr(os, "getuid") else uid
    problems = [f"env:{n}" for n in sorted(env) if n not in IMAGE_ENV]
    problems += [f"env-value:{n}" for n in sorted(env) if SECRET_VALUE.search(env[n])]
    if mounts is None:
        problems.append("mounts:unreadable")
    else:
        extra = {
            m
            for m in mounts
            if m not in MOUNTS and m.split("/")[1:2] not in (["proc"], ["sys"], ["dev"])
        }
        problems += [f"mount:{m}" for m in sorted(extra)]
    if ifaces is None:
        problems.append("network:unreadable")
    elif sorted(ifaces) != ["lo"]:
        problems.append("network:" + ",".join(sorted(ifaces)))
    if uid is None or uid == 0:
        problems.append("user:root-or-unknown")
    if os.access(app, os.W_OK):
        problems.append("fs:app-writable")
    if Path("/run/secrets").exists():
        problems.append("file:/run/secrets")
    problems += [
        f"file:{p.relative_to(app)}"
        for p in sorted(app.rglob("*"))
        if SECRET_FILE.fullmatch(p.name)
    ]
    return problems


def _code_sha256() -> dict[str, str]:
    return {v: c.sha256((DEMO_DIR / v / "service.py").read_bytes()) for v in c.VARIANTS}


def _result(status: str, **fields: Any) -> dict[str, Any]:
    base: dict[str, Any] = dict.fromkeys(
        ("variant", "exit_code", "duration_ms", "test_hash", "fixture_hash"), None
    )
    base |= {"code_sha256": None, "failing_line": None, "output": ""}
    return {**base, "status": status, **fields}


def run_job(raw: bytes) -> dict[str, Any]:
    """Run one Job_Spec and return its Run_Result; never runs inbox content."""
    job = c.parse_job(raw)
    if job is None:
        return _result("invalid_job")
    fixture, variant = job["fixture"], job["variant"]
    code = c.render(fixture, job["invariant"])
    hashes = {
        "test_hash": c.sha256(code.encode()),
        "fixture_hash": c.sha256(c.fixture_json(fixture)),
    }
    ran = {"variant": variant, "code_sha256": _code_sha256(), **hashes}
    if (job["test_hash"], job["fixture_hash"]) != tuple(hashes.values()):
        return _result("hash_mismatch", **ran)
    work = Path(tempfile.mkdtemp())
    try:
        test = work / "test_checkout_v1.py"
        test.write_text(code, encoding="utf-8")
        env = {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
        env |= {
            "CHECKOUT_VARIANT": variant,
            "PYTHONDONTWRITEBYTECODE": "1",
            "TMPDIR": str(work),
        }
        argv = [sys.executable, "-m", "pytest", str(test), "-q", "-p", "testing"]
        argv += ["-p", "no:cacheprovider", "--tb=native", "--rootdir", str(work)]
        argv += ["--basetemp", str(work / "pt")]
        start = time.monotonic()
        try:
            proc = subprocess.run(  # noqa: S603
                argv,
                cwd=DEMO_DIR,  # `python -m` puts the demo dir on sys.path
                env=env,
                capture_output=True,
                text=True,
                timeout=RUN_TIMEOUT_S,
            )
        except subprocess.TimeoutExpired:
            return _result("timeout", duration_ms=RUN_TIMEOUT_S * 1000, **ran)
        out = proc.stdout + proc.stderr
        return _result(
            "ran",
            exit_code=proc.returncode,
            duration_ms=int((time.monotonic() - start) * 1000),
            failing_line=c.failing_line(out),
            output=c.redact_output(out),
            **ran,
        )
    finally:
        shutil.rmtree(work, ignore_errors=True)  # also deletes the SQLite fixture


def run_pass(inbox: Path, outbox: Path, require_isolation: bool = False) -> None:
    """Answer every pending job once, then delete results whose job is gone.

    With ``require_isolation`` a job runs only if every isolation check passes;
    otherwise it is answered ``isolation_failed`` (INCONCLUSIVE in the API) and
    nothing is executed.
    """
    jobs = {p.name for p in inbox.iterdir() if JOB_NAME.fullmatch(p.name)}
    pending = [n for n in sorted(jobs) if not (outbox / n).exists()]
    problems = isolation_problems() if require_isolation and pending else []
    if problems:
        print(
            "replay refused: isolation check failed:",
            ", ".join(problems),
            file=sys.stderr,
        )
    for name in sorted(jobs):
        if (outbox / name).exists():
            continue
        try:
            with (inbox / name).open("rb") as f:
                raw = f.read(c.MAX_JOB_BYTES + 1)
        except OSError:
            continue  # the API deleted it meanwhile
        tmp = outbox / f".{name}.tmp"
        if problems:
            result = _result(
                "isolation_failed",
                output="isolation check failed: " + ", ".join(problems),
            )
        else:
            result = run_job(raw)
        tmp.write_text(json.dumps(result), encoding="utf-8")
        os.replace(tmp, outbox / name)
    for p in outbox.iterdir():
        if JOB_NAME.fullmatch(p.name) and p.name not in jobs:
            p.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m replay")
    ap.add_argument("--once", action="store_true", help="one pass, then exit")
    ap.add_argument(
        "--require-isolation",
        action="store_true",
        help="refuse every job unless the sandbox isolation checks pass",
    )
    ap.add_argument("inbox", type=Path)
    ap.add_argument("outbox", type=Path)
    args = ap.parse_args(argv)
    while True:
        run_pass(args.inbox, args.outbox, args.require_isolation)
        if args.once:
            return
        time.sleep(0.2)


if __name__ == "__main__":
    main()
