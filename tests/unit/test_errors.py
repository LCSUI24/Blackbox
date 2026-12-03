"""Shared error shape: reducer and handlers never echo input (R10.5, R11.8)."""

from typing import Annotated
from uuid import UUID

from api.auth import require_project
from api.errors import ApiError, install_error_handlers, reduce_validation_errors
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from httpx import Response
from pydantic import BaseModel, ConfigDict

SECRET = "SEEDED-SECRET-1"  # noqa: S105 - planted to prove it never comes back


class Ev(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sequence: int


class Batch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    events: list[Ev]


def _client() -> TestClient:
    app = FastAPI()
    install_error_handlers(app)

    @app.post("/batch")
    async def batch(body: Batch) -> dict[str, int]:
        return {"n": len(body.events)}

    @app.get("/teapot")
    async def teapot() -> None:
        raise ApiError(418, "teapot", "short and stout", headers={"X-T": "1"})

    @app.get("/auth")
    async def auth(pid: Annotated[UUID, Depends(require_project)]) -> str:
        return str(pid)

    @app.get("/q")
    async def q(token: int, limit: int = 1) -> int:
        return token + limit

    @app.get("/items/{item_id}")
    async def item(item_id: int) -> int:
        return item_id

    return TestClient(app)


def test_reducer_maps_event_index_and_drops_input() -> None:
    errs = [
        {
            "loc": ("body", "events", 3, "safe_payload"),
            "type": "dict_type",
            "msg": f"bad {SECRET}",
            "input": SECRET,
            "ctx": {"x": SECRET},
        },
        {"loc": ("body",), "type": "json_invalid", "msg": SECRET},
    ]
    assert reduce_validation_errors(errs) == [
        {"event_index": 3, "field": "safe_payload", "reason": "dict_type"},
        {"event_index": None, "field": None, "reason": "json_invalid"},
    ]


def test_validation_422_shape_without_input() -> None:
    r = _client().post(
        "/batch",
        json={"events": [{"sequence": 1}, {"sequence": SECRET, "project_id": SECRET}]},
    )
    assert r.status_code == 422
    assert SECRET not in r.text
    err = r.json()["error"]
    assert err["code"] == "validation_error"
    assert {"event_index": 1, "field": "sequence", "reason": "int_parsing"} in err[
        "details"
    ]
    assert {
        "event_index": 1,
        "field": "project_id",
        "reason": "extra_forbidden",
    } in err["details"]


def test_api_error_and_http_error_shape() -> None:
    c = _client()
    r = c.get("/teapot")
    assert r.status_code == 418 and r.headers["X-T"] == "1"
    assert r.json() == {
        "error": {"code": "teapot", "message": "short and stout", "details": []}
    }
    r = c.get("/nope")
    assert r.status_code == 404
    assert r.json()["error"]["code"] == "not_found"


def test_auth_rejects_missing_or_wrong_scheme_before_db() -> None:
    c = _client()  # no app.state.sessionmaker: these must short-circuit
    for headers in (
        {},
        {"Authorization": f"Basic {SECRET}"},
        {"Authorization": "Bearer "},
    ):
        r = c.get("/auth", headers=headers)
        assert r.status_code == 401
        assert r.headers["WWW-Authenticate"] == "Bearer"
        assert r.json()["error"]["code"] == "unauthorized"
        assert SECRET not in r.text


def test_reducer_strips_query_and_path_and_redacts_forbidden() -> None:
    errs = [
        {"loc": ("query", "limit"), "type": "int_parsing", "input": SECRET},
        {"loc": ("path", "item_id"), "type": "int_parsing", "input": SECRET},
        {"loc": ("query", "token"), "type": "int_parsing", "input": SECRET},
        {"loc": ("body", "events", 0, "access_token"), "type": "extra_forbidden"},
    ]
    assert reduce_validation_errors(errs) == [
        {"event_index": None, "field": "limit", "reason": "int_parsing"},
        {"event_index": None, "field": "item_id", "reason": "int_parsing"},
        {"event_index": None, "field": "<redacted>", "reason": "int_parsing"},
        {"event_index": 0, "field": "<redacted>", "reason": "extra_forbidden"},
    ]


def _details(r: Response) -> list[dict[str, object]]:
    assert r.status_code == 422
    assert SECRET not in r.text
    details: list[dict[str, object]] = r.json()["error"]["details"]
    return details


def test_query_and_path_422_fields() -> None:
    c = _client()
    assert _details(c.get("/q", params={"token": 1, "limit": SECRET})) == [
        {"event_index": None, "field": "limit", "reason": "int_parsing"}
    ]
    assert _details(c.get("/q", params={"token": SECRET})) == [
        {"event_index": None, "field": "<redacted>", "reason": "int_parsing"}
    ]
    assert _details(c.get(f"/items/{SECRET}")) == [
        {"event_index": None, "field": "item_id", "reason": "int_parsing"}
    ]


def test_forbidden_body_field_names_redacted() -> None:
    c = _client()
    r = c.post("/batch", json={"events": [], "api_key": SECRET})
    assert _details(r) == [
        {"event_index": None, "field": "<redacted>", "reason": "extra_forbidden"}
    ]
    r = c.post("/batch", json={"events": [{"sequence": 1, "access_token": SECRET}]})
    assert _details(r) == [
        {"event_index": 0, "field": "<redacted>", "reason": "extra_forbidden"}
    ]
    assert "api_key" not in r.text and "access_token" not in r.text
