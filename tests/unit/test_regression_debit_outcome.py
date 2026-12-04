"""checkout_debits_once regression test outcome per variant, run in a subprocess.

Buggy fails at the debit assertion, fixed passes, 5 repeats (Req 4.1, 4.2, 6.4).
"""

import os
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parents[2] / "examples" / "checkout-demo"
TEST_FILE = DEMO / "regression" / "test_checkout_debits_once.py"
DEBIT_LINE = "assert db.read_balance(db.SEED_USER_ID) == INITIAL_BALANCE - AMOUNT"


def _run(variant: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "CHECKOUT_VARIANT": variant}
    return subprocess.run(  # noqa: S603
        [
            sys.executable,
            "-m",
            "pytest",
            str(TEST_FILE.relative_to(DEMO)),
            "-q",
            "-p",
            "no:cacheprovider",
            "--tb=native",
            "--rootdir",
            str(DEMO),
        ],
        cwd=DEMO,  # `python -m` puts the demo dir on sys.path
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )


def test_debit_line_is_in_the_test_file() -> None:
    assert DEBIT_LINE in TEST_FILE.read_text(encoding="utf-8")


@pytest.mark.parametrize("repeat", range(5))
def test_regression_fails_on_buggy_debit(repeat: int) -> None:
    result = _run("buggy")
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "1 failed" in out, out
    # native traceback: the last source line shown is the failing assertion
    frames = out.split("AssertionError")[0]
    assert frames.rstrip().splitlines()[-1].strip() == DEBIT_LINE, out
    assert "AssertionError: assert 200000 == (500000 - 150000)" in out, out


@pytest.mark.parametrize("repeat", range(5))
def test_regression_passes_on_fixed(repeat: int) -> None:
    result = _run("fixed")
    assert result.returncode == 0, result.stdout + result.stderr
