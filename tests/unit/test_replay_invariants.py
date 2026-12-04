"""Host replay proof per Supported_Invariant via `python -m replay --once`.

**Validates: Requirements 6.1, 6.4, 6.5, 9.3**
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
FIXTURE_HASH = c.sha256(c.fixture_json(FIXTURE))
CODE_SHA = {v: c.sha256((DEMO / v / "service.py").read_bytes()) for v in c.VARIANTS}
# Recorded from the buggy debit run; the 7.1 dashboard fixture copies it verbatim.
DEBIT_ASSERTION = "AssertionError: assert 200000 == (500000 - 150000)"
ASSERTIONS = {c.INVARIANT: "AssertionError: assert 350000 == 500000"}
ASSERTIONS[c.DEBIT_INVARIANT] = DEBIT_ASSERTION


def _hash(invariant: str) -> str:
    return c.sha256(c.render(FIXTURE, invariant).encode())


def _job(variant: str, invariant: str, test_hash: str | None = None) -> bytes:
    return json.dumps(
        {
            "adapter": "checkout_v1",
            "invariant": invariant,
            "variant": variant,
            "fixture": FIXTURE,
            "test_hash": test_hash or _hash(invariant),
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
    env = {**os.environ, "TMPDIR": str(scratch), "TEMP": str(scratch)}
    env["TMP"] = str(scratch)
    argv = [sys.executable, "-m", "replay", "--once", str(inbox), str(outbox)]
    proc = subprocess.run(  # noqa: S603
        argv, cwd=DEMO, env=env, capture_output=True, text=True, timeout=120
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert list(scratch.iterdir()) == []


def _read(outbox: Path, name: str) -> dict[str, Any]:
    result: dict[str, Any] = json.loads((outbox / name).read_text(encoding="utf-8"))
    return result


@pytest.mark.parametrize("repeat", range(5))
@pytest.mark.parametrize("invariant", list(c.TEMPLATES))
def test_invariant_fails_on_buggy_passes_on_fixed(
    dirs: tuple[Path, Path, Path], invariant: str, repeat: int
) -> None:
    inbox, outbox, scratch = dirs
    th = _hash(invariant)
    (inbox / f"{'b' * 32}.json").write_bytes(_job("buggy", invariant))
    (inbox / f"{'f' * 32}.json").write_bytes(_job("fixed", invariant))
    _once(inbox, outbox, scratch)
    rb, rf = _read(outbox, f"{'b' * 32}.json"), _read(outbox, f"{'f' * 32}.json")
    for r, v in ((rb, "buggy"), (rf, "fixed")):
        assert (r["status"], r["variant"]) == ("ran", v), r["output"]
        assert r["code_sha256"] == CODE_SHA
        assert (r["test_hash"], r["fixture_hash"]) == (th, FIXTURE_HASH)
    assert rb["failing_line"] == c.EXPECTED_LINES[invariant], rb["output"]
    assert ASSERTIONS[invariant] in rb["output"].splitlines(), rb["output"]
    b = c.classify(rb, "buggy", th, FIXTURE_HASH, invariant)
    f = c.classify(rf, "fixed", th, FIXTURE_HASH, invariant)
    assert (b, f) == ("FAIL_EXPECTED", "PASS"), (rb["output"], rf["output"])
    assert c.verdict(b, f, rb, rf, th, FIXTURE_HASH) == "VERIFIED"


def test_unknown_invariant_and_tampered_hash_run_nothing(
    dirs: tuple[Path, Path, Path],
) -> None:
    inbox, outbox, scratch = dirs
    unknown, tampered = f"{'1' * 32}.json", f"{'2' * 32}.json"
    # the other template's hash: proves the runner renders the job's invariant
    cross = f"{'3' * 32}.json"
    (inbox / unknown).write_bytes(_job("buggy", "stock_never_negative", "0" * 64))
    (inbox / tampered).write_bytes(_job("buggy", c.DEBIT_INVARIANT, "0" * 64))
    (inbox / cross).write_bytes(_job("buggy", c.DEBIT_INVARIANT, _hash(c.INVARIANT)))
    _once(inbox, outbox, scratch)
    assert _read(outbox, unknown)["status"] == "invalid_job"
    for name in (tampered, cross):
        r = _read(outbox, name)
        assert r["status"] == "hash_mismatch"
        assert (r["test_hash"], r["exit_code"]) == (_hash(c.DEBIT_INVARIANT), None)
