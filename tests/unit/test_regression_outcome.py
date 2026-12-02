"""Regression test outcome per variant, run in a subprocess (R18.3-R18.6).

**Property 11: CP-11 Checkout Characterization and Regression**
**Validates: Requirements 18.3, 18.4, 18.5, 18.6**
"""

import os
import subprocess  # noqa: S404  # fixed argv, no shell
import sys
from pathlib import Path

import pytest

DEMO = Path(__file__).resolve().parents[2] / "examples" / "checkout-demo"
TEST_FILE = DEMO / "regression" / "test_failed_checkout_keeps_balance.py"
BALANCE_LINE = next(
    line.strip()
    for line in TEST_FILE.read_text(encoding="utf-8").splitlines()
    if "read_balance" in line
)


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


@pytest.mark.parametrize("repeat", range(5))
def test_regression_fails_on_buggy_balance(repeat: int) -> None:
    result = _run("buggy")
    out = result.stdout + result.stderr
    assert result.returncode == 1, out
    assert "1 failed" in out, out
    # native traceback: the last source line shown is the failing assertion
    frames = out.split("AssertionError")[0]
    assert frames.rstrip().splitlines()[-1].strip() == BALANCE_LINE, out
    assert "AssertionError: assert 350000 == 500000" in out, out


@pytest.mark.parametrize("repeat", range(5))
def test_regression_passes_on_fixed(repeat: int) -> None:
    result = _run("fixed")
    assert result.returncode == 0, result.stdout + result.stderr
