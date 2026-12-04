"""Replay sandbox loop: `python -m replay [--once] INBOX OUTBOX` (Req 3.3 to 3.6).

Inbox files are data only: the test is re-rendered from the bundled template.
"""

import argparse
import json
import os
import re
import shutil
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from api import checkout_v1 as c

DEMO_DIR = Path(__file__).resolve().parent
JOB_NAME = re.compile(r"[0-9a-f]{32}\.json")
RUN_TIMEOUT_S = 30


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


def run_pass(inbox: Path, outbox: Path) -> None:
    """Answer every pending job once, then delete results whose job is gone."""
    jobs = {p.name for p in inbox.iterdir() if JOB_NAME.fullmatch(p.name)}
    for name in sorted(jobs):
        if (outbox / name).exists():
            continue
        try:
            with (inbox / name).open("rb") as f:
                raw = f.read(c.MAX_JOB_BYTES + 1)
        except OSError:
            continue  # the API deleted it meanwhile
        tmp = outbox / f".{name}.tmp"
        tmp.write_text(json.dumps(run_job(raw)), encoding="utf-8")
        os.replace(tmp, outbox / name)
    for p in outbox.iterdir():
        if JOB_NAME.fullmatch(p.name) and p.name not in jobs:
            p.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(prog="python -m replay")
    ap.add_argument("--once", action="store_true", help="one pass, then exit")
    ap.add_argument("inbox", type=Path)
    ap.add_argument("outbox", type=Path)
    args = ap.parse_args(argv)
    while True:
        run_pass(args.inbox, args.outbox)
        if args.once:
            return
        time.sleep(0.2)


if __name__ == "__main__":
    main()
