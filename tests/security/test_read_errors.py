"""Read_API error safety (R1.11, R2.2, R2.8, R22.1, R22.9).

Every malformed read request is a 422 Error_Body naming the parameter and a
reason code, never the value; a forbidden parameter name is `"<redacted>"`;
logs from app start to the last request carry neither keys nor their hashes.
"""

import base64
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
from api.keys import hash_key
from fastapi.testclient import TestClient

from tests._read_endpoints import INCIDENT_ENDPOINTS, READ_ENDPOINTS, TRACE_ENDPOINTS
from tests.security.conftest import KEY_A, READ_KEY_A

ID = "00000000-0000-0000-0000-0000000000aa"
AUTH = {"Authorization": "Bearer " + READ_KEY_A}
TS = "2026-01-01T00:00:00+00:00"


def _url(template: str) -> str:
    return template.format(trace_id=ID, incident_id=ID)


def _b64(value: Any) -> str:
    raw = json.dumps(value, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


# (path, params, field, reason); every value that could be echoed is a seeded secret.
CASES: list[tuple[str, dict[str, str], str, str]] = [
    *[
        (_url(e), {"foo": "SEEDED-SECRET-1"}, "foo", "extra_forbidden")
        for e in READ_ENDPOINTS
    ],
    *[
        (_url(e), {"token": "SEEDED-SECRET-2"}, "<redacted>", "extra_forbidden")
        for e in READ_ENDPOINTS
    ],
    ("/api/v1/incidents", {"limit": "0"}, "limit", "greater_than_equal"),
    ("/api/v1/incidents", {"limit": "101"}, "limit", "less_than_equal"),
    ("/api/v1/incidents", {"limit": "x"}, "limit", "int_parsing"),
    ("/api/v1/incidents", {"limit": "SEEDED-SECRET-3"}, "limit", "int_parsing"),
    *[
        ("/api/v1/incidents", {"cursor": c}, "cursor", "invalid_cursor")
        for c in [
            "SEEDED-SECRET-4!",  # outside the base64url alphabet
            "a",  # base64url alphabet, but not decodable
            _b64({"ts": "SEEDED-SECRET-5"}),  # wrong JSON shape
            _b64([TS]),
            _b64([TS, ID, "SEEDED-SECRET-6"]),
            _b64([1, 2]),
            _b64(["2026-01-01T00:00:00", ID]),  # naive datetime
            _b64([TS, "SEEDED-SECRET-7"]),  # bad UUID
        ]
    ],
    *[
        (e.format(trace_id="SEEDED-SECRET-8"), {}, "trace_id", "uuid_parsing")
        for e in TRACE_ENDPOINTS
    ],
    *[
        (e.format(incident_id="SEEDED-SECRET-9"), {}, "id", "uuid_parsing")
        for e in INCIDENT_ENDPOINTS
    ],
]


@pytest.fixture
def debug_logs(caplog: pytest.LogCaptureFixture) -> pytest.LogCaptureFixture:
    caplog.set_level(logging.DEBUG)  # before the app starts, so bootstrap is seen
    return caplog


@pytest.fixture
def reader(
    debug_logs: pytest.LogCaptureFixture, sec_client: TestClient
) -> Iterator[TestClient]:
    yield sec_client  # requested after debug_logs so app startup is captured


@pytest.mark.parametrize(("path", "params", "field", "reason"), CASES)
def test_read_422_is_safe(
    reader: TestClient, path: str, params: dict[str, str], field: str, reason: str
) -> None:
    r = reader.get(path, params=params, headers=AUTH)
    assert r.status_code == 422, r.text
    assert r.json() == {
        "error": {
            "code": "validation_error",
            "message": "Request validation failed",
            "details": [{"event_index": None, "field": field, "reason": reason}],
        }
    }
    assert "SEEDED-SECRET" not in r.text
    assert "SEEDED-SECRET" not in json.dumps(dict(r.headers))


def test_logs_carry_no_keys_or_hashes(
    reader: TestClient, debug_logs: pytest.LogCaptureFixture
) -> None:
    for path, params, _, _ in CASES:
        assert reader.get(path, params=params, headers=AUTH).status_code == 422
    assert reader.get("/api/v1/overview", headers=AUTH).status_code == 200

    records = debug_logs.get_records("setup") + debug_logs.get_records("call")
    assert records  # logging was captured
    text = "\n".join(debug_logs.handler.format(r) for r in records)
    for secret in (KEY_A, READ_KEY_A, hash_key(KEY_A), hash_key(READ_KEY_A)):
        assert secret not in text
        for r in records:
            assert r.exc_info is None or secret not in repr(r.exc_info[1])
