"""Read-key generator CLI (Req 1.4)."""

import base64

import pytest
from api.keys import main


def test_new_read_prints_one_bbr_key(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["new-read"]) == 0
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1
    key = lines[0]
    assert key.startswith("bbr_") and len(key) == 4 + 43
    assert len(base64.urlsafe_b64decode(key[4:] + "=")) == 32
