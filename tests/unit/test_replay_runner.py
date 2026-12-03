"""Host replay proof: `python -m replay --once` as a real subprocess (Req 7.3).

**Validates: Requirements 3.3, 3.4, 3.5, 3.6, 4.2, 7.3**
"""

import json
import os
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
from pathlib import Path
from typing import Any

import pytest
from api import checkout_v1 as c

DEMO = Path(__file__).resolve().parents[2] / "examples" / "checkout-demo"
FIXTURE = {"initial_balance": 500_000, "amount": 150_000, "initial_orders": 0}
TEST_HASH = c.sha256(c.render(FIXTURE).encode())
FIXTURE_HASH = c.sha256(c.fixture_json(FIXTURE))
CODE_SHA = {v: c.sha256((DEMO / v / "service.py").read_bytes()) for v in c.VARIANTS}


def _job(variant: str, test_hash: str = TEST_HASH) -> bytes:
    return json.dumps(
        {
            "adapter": "checkout_v1",
            "invariant": c.INVARIANT,
            "variant": variant,
            "fixture": FIXTURE,
            "test_hash": test_hash,
            "fixture_hash": FIXTURE_HASH,
        }
    ).encode()


@pytest.fixture
def dirs(tmp_path: Path) -> tuple[Path, Path, Path]:
    paths = tuple(tmp_path / n for n in ("inbox", "outbox", "scratch"))
    for p in paths:
        p.mkdir()
    return paths  # type: ignore[return-value]


def _once(inbox: Path, outbox: Path, scratch: Path) -> None:
    # scratch is the runner's temp dir, so leftover work dirs or SQLite files show up
    env = {**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch)}
    env["TMP"] = str(scratch)
    argv = [sys.executable, "-m", "replay", "--once", str(inbox), str(outbox)]
    proc = subprocess.run(  # noqa: S603
        argv, cwd=DEMO, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert list(scratch.iterdir()) == []  # work dir and SQLite fixture removed


def _read(outbox: Path, name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((outbox / name).read_text(encoding="utf-8"))
    return result


@pytest.mark.parametrize("repeat", range(5))
def test_same_artifact_fails_on_buggy_passes_on_fixed(
    dirs: tuple[Path, Path, Path], repeat: int
) -> None:
    inbox, outbox, scratch = dirs
    (inbox / f"{'b' * 32}.json").write_bytes(_job("buggy"))
    (inbox / f"{'f' * 32}.json").write_bytes(_job("fixed"))
    _once(inbox, outbox, scratch)
    rb, rf = _read(outbox, f"{'b' * 32}.json"), _read(outbox, f"{'f' * 32}.json")
    for r, v in ((rb, "buggy"), (rf, "fixed")):
        assert r["variant"] == v
        assert r["code_sha256"] == CODE_SHA
        assert (r["test_hash"], r["fixture_hash"]) == (TEST_HASH, FIXTURE_HASH)
    assert rb["failing_line"] == c.BALANCE_LINE, rb["output"]
    assert "AssertionError: assert 350000 == 500000" in rb["output"], rb["output"]
    b = c.classify(rb, "buggy", TEST_HASH, FIXTURE_HASH)
    f = c.classify(rf, "fixed", TEST_HASH, FIXTURE_HASH)
    assert (b, f) == ("FAIL_EXPECTED", "PASS"), (rb["output"], rf["output"])
    assert c.verdict(b, f, rb, rf, TEST_HASH, FIXTURE_HASH) == "VERIFIED"


def test_refused_jobs_run_nothing_and_orphans_are_deleted(
    dirs: tuple[Path, Path, Path],
) -> None:
    inbox, outbox, scratch = dirs
    tampered, unknown = f"{'1' * 32}.json", f"{'2' * 32}.json"
    (inbox / tampered).write_bytes(_job("buggy", test_hash="0" * 64))
    (inbox / unknown).write_bytes(_job("prod"))
    _once(inbox, outbox, scratch)
    r = _read(outbox, tampered)
    assert r["status"] == "hash_mismatch"
    assert (r["test_hash"], r["exit_code"]) == (TEST_HASH, None)
    assert _read(outbox, unknown)["status"] == "invalid_job"

    for name in (tampered, unknown):
        (inbox / name).unlink()
    _once(inbox, outbox, scratch)
    assert list(outbox.iterdir()) == []
