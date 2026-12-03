"""classify and verdict examples for checkout_v1 (Req 4.2, 4.3, 4.6)."""

from typing import Any

import pytest
from api.checkout_v1 import BALANCE_LINE, classify, verdict

TH, FH = "a" * 64, "b" * 64
CODE = {"buggy": "c" * 64, "fixed": "d" * 64}
FAIL_OUT = f"    {BALANCE_LINE}\nAssertionError\n1 failed in 0.40s\n"
PASS_OUT = ".\n1 passed, 1 warning in 0.31s\n"  # noqa: S105  # pytest output


def run(variant: str | None = "buggy", **kw: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "variant": variant,
        "status": "ran",
        "exit_code": 1,
        "duration_ms": 812,
        "test_hash": TH,
        "fixture_hash": FH,
        "code_sha256": CODE,
        "failing_line": BALANCE_LINE,
        "output": FAIL_OUT,
    }
    r.update(kw)
    return r


PASSING = {"exit_code": 0, "failing_line": None, "output": PASS_OUT}


def test_fail_expected() -> None:
    assert classify(run(), "buggy", TH, FH) == "FAIL_EXPECTED"


def test_pass_ignores_warning() -> None:
    assert classify(run("fixed", **PASSING), "fixed", TH, FH) == "PASS"


@pytest.mark.parametrize(
    "r",
    [
        None,
        "ran",
        run(status="timeout", exit_code=None),
        run(status="hash_mismatch", exit_code=None),
        run(status="invalid_job", variant=None, exit_code=None),
        run(test_hash="e" * 64),
        run(fixture_hash="e" * 64),
        run(variant="fixed"),
        {k: v for k, v in run().items() if k != "code_sha256"},
        run(code_sha256={"buggy": "c" * 64}),
        run(code_sha256={"buggy": "c" * 64, "fixed": "XYZ"}),
        run(code_sha256="c" * 64),
        run(failing_line="assert response.status_code == 500"),
        run(output="ERROR collecting test_checkout_v1.py\n1 error in 0.10s\n"),
        run(exit_code=0, failing_line=None, output="..\n2 passed in 0.30s\n"),
        run(exit_code="1"),
        run(exit_code=True),
        run(output=None),
    ],
)
def test_inconclusive(r: object) -> None:
    assert classify(r, "buggy", TH, FH) == "INCONCLUSIVE"


B, F = run(), run("fixed", **PASSING)
OUTCOMES = ("FAIL_EXPECTED", "PASS", "INCONCLUSIVE")


@pytest.mark.parametrize("b", OUTCOMES)
@pytest.mark.parametrize("f", OUTCOMES)
def test_verdict_table(b: str, f: str) -> None:
    if "INCONCLUSIVE" in (b, f):
        want = "INCONCLUSIVE"
    elif (b, f) == ("FAIL_EXPECTED", "PASS"):
        want = "VERIFIED"
    else:
        want = "NOT_VERIFIED"
    assert verdict(b, f, B, F, TH, FH) == want


@pytest.mark.parametrize(
    ("rb", "rf"),
    [
        (F, B),  # swapped reported variants
        (run(test_hash="e" * 64), F),
        (B, run("fixed", fixture_hash="e" * 64)),
        (None, F),
    ],
)
def test_verdict_needs_matching_runs(rb: object, rf: object) -> None:
    assert verdict("FAIL_EXPECTED", "PASS", rb, rf, TH, FH) == "NOT_VERIFIED"
