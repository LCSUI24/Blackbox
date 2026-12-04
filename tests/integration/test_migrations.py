"""Migration 0002_read_keys (incident-explorer R1.1).

**Validates: Requirements 1.1**
"""

import asyncio
from collections.abc import Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests._db import truncate_all

ALEMBIC_INI = Path(__file__).resolve().parents[2] / "services" / "api" / "alembic.ini"
REV_0001 = "0001_initial_capture_ingestion"


def _run(engine: AsyncEngine, fn: Callable[[AsyncConnection], Awaitable[Any]]) -> Any:
    async def go() -> Any:
        async with engine.begin() as conn:
            return await fn(conn)

    return asyncio.run(go())


@pytest.fixture
def alembic_cfg(db_engine: AsyncEngine, db_url: str) -> Iterator[Config]:
    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", db_url)
    yield cfg
    command.upgrade(cfg, "head")  # leave the DB at head for other tests
    asyncio.run(truncate_all(db_engine))


async def _schema(conn: AsyncConnection) -> dict[str, Any]:
    cols = await conn.execute(
        text(
            "SELECT column_name, data_type, is_nullable, column_default "
            "FROM information_schema.columns WHERE table_name = 'projects'"
        )
    )
    cons = await conn.execute(
        text(
            "SELECT conname, contype::text, pg_get_constraintdef(oid) "
            "FROM pg_constraint "
            "WHERE conrelid = 'projects'::regclass"
        )
    )
    idx = await conn.execute(
        text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'")
    )
    return {
        "columns": {r[0]: r[1:] for r in cols},
        "constraints": {r[0]: r[1:] for r in cons},
        "indexes": {r[0]: r[1] for r in idx},
    }


def test_head_has_columns_constraints_and_indexes(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    s = _run(db_engine, _schema)
    assert s["columns"]["read_key_hash"][:2] == ("text", "YES")
    data_type, nullable, default = s["columns"]["is_demo"]
    assert (data_type, nullable, default) == ("boolean", "NO", "false")
    assert s["constraints"]["uq_projects_read_key_hash"][0] == "u"
    kind, check = s["constraints"]["ck_projects_keys_differ"]
    assert kind == "c" and "IS DISTINCT FROM" in check
    incidents_idx = s["indexes"]["idx_incidents_list"]
    traces_idx = s["indexes"]["idx_traces_list"]
    assert "(project_id, opened_at DESC, id DESC)" in incidents_idx
    assert "(project_id, last_received_at DESC, id DESC)" in traces_idx


def test_existing_rows_get_is_demo_false(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    command.downgrade(alembic_cfg, REV_0001)

    async def insert_old(conn: AsyncConnection) -> None:
        await conn.execute(
            text("INSERT INTO projects (name, key_hash) VALUES ('old', 'hash-old')")
        )

    _run(db_engine, insert_old)
    command.upgrade(alembic_cfg, "head")

    async def read(conn: AsyncConnection) -> list[Any]:
        rows = await conn.execute(text("SELECT is_demo, read_key_hash FROM projects"))
        return [tuple(r) for r in rows]

    assert _run(db_engine, read) == [(False, None)]


def test_equal_key_and_read_key_hash_rejected(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    async def insert_equal(conn: AsyncConnection) -> None:
        await conn.execute(
            text(
                "INSERT INTO projects (name, key_hash, read_key_hash) "
                "VALUES ('p', 'same', 'same')"
            )
        )

    with pytest.raises(IntegrityError, match="ck_projects_keys_differ"):
        _run(db_engine, insert_equal)


def test_downgrade_to_0001_and_upgrade_again(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    command.downgrade(alembic_cfg, REV_0001)
    s = _run(db_engine, _schema)
    assert {"read_key_hash", "is_demo"}.isdisjoint(s["columns"])
    assert {"uq_projects_read_key_hash", "ck_projects_keys_differ"}.isdisjoint(
        s["constraints"]
    )
    assert {"idx_incidents_list", "idx_traces_list"}.isdisjoint(s["indexes"])

    command.upgrade(alembic_cfg, "head")
    s = _run(db_engine, _schema)
    assert {"read_key_hash", "is_demo"} <= s["columns"].keys()
    assert {"idx_incidents_list", "idx_traces_list"} <= s["indexes"].keys()


# --- Migration 0003_verification (incident-to-verification R1.1, 2.1, 4.4, 5.2, 6.1)
# ruff: noqa: S608 - SQL below is built only from this module's constants

REV_0002 = "0002_read_keys"
PA = "00000000-0000-0000-0000-00000000000a"
PB = "00000000-0000-0000-0000-00000000000b"
TR = "00000000-0000-0000-0000-0000000000c1"
INC = "00000000-0000-0000-0000-0000000000d1"
ART = "00000000-0000-0000-0000-0000000000e1"
HEX = "a" * 64
NEW_TABLES = {"analyses", "test_artifacts", "verifications"}
NEW_INDEXES = {
    "idx_analyses_incident",
    "idx_analyses_quota",
    "idx_test_artifacts_incident",
    "idx_verifications_test",
    "idx_verifications_quota",
}
T0 = "'2026-01-01T12:00:00Z'"


def _analysis_sql(project: str = PA, confidence: str = "low") -> str:
    return (
        "INSERT INTO analyses (project_id, incident_id, root_cause, confidence, "
        f"source, llm_attempted, created_at) VALUES ('{project}', '{INC}', 'r', "
        f"'{confidence}', 'rules', false, {T0})"
    )


def _artifact_sql(
    project: str = PA,
    adapter: str = "checkout_v1",
    invariant: str = "failed_checkout_keeps_balance",
    test_hash: str = HEX,
) -> str:
    return (
        "INSERT INTO test_artifacts (project_id, id, incident_id, adapter, "
        "invariant_id, fixture, code, test_hash, fixture_hash, created_at) VALUES "
        f"('{project}', '{ART}', '{INC}', '{adapter}', '{invariant}', '{{}}', 'c', "
        f"'{test_hash}', '{HEX}', {T0})"
    )


def _verification_sql(project: str = PA, verdict: str = "VERIFIED") -> str:
    return (
        "INSERT INTO verifications (project_id, test_artifact_id, verdict, buggy_run, "
        f"fixed_run, started_at, finished_at, created_at) VALUES ('{project}', "
        f"'{ART}', '{verdict}', '{{}}', '{{}}', {T0}, {T0}, {T0})"
    )


def _exec(engine: AsyncEngine, *sqls: str) -> None:
    async def go(conn: AsyncConnection) -> None:
        for sql in sqls:
            await conn.execute(text(sql))

    _run(engine, go)


@pytest.fixture
def incident_a(db_engine: AsyncEngine) -> None:
    """Projects A and B, and one trace with an incident owned by A."""
    _exec(
        db_engine,
        "INSERT INTO projects (id, name, key_hash) VALUES "
        f"('{PA}', 'a', 'ha'), ('{PB}', 'b', 'hb')",
        f"INSERT INTO traces (project_id, id, last_received_at) VALUES "
        f"('{PA}', '{TR}', {T0})",
        "INSERT INTO incidents (id, project_id, trace_id, trigger, opened_at, "
        f"last_seen_at) VALUES ('{INC}', '{PA}', '{TR}', 'http_5xx', {T0}, {T0})",
    )


async def _names(conn: AsyncConnection) -> tuple[set[str], set[str], set[str]]:
    tables = await conn.execute(
        text("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
    )
    idx = await conn.execute(
        text("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
    )
    cons = await conn.execute(text("SELECT conname FROM pg_constraint"))
    return set(tables.scalars()), set(idx.scalars()), set(cons.scalars())


def test_0003_tables_indexes_and_constraint_exist(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    tables, idx, cons = _run(db_engine, _names)
    assert NEW_TABLES <= tables
    assert NEW_INDEXES <= idx
    assert "uq_incidents_project_id_id" in cons


@pytest.mark.parametrize(
    "sql",
    [
        _analysis_sql(confidence="certain"),
        _artifact_sql(adapter="generic"),
        _artifact_sql(invariant="other"),
        _artifact_sql(test_hash="A" * 64),
        _artifact_sql(test_hash="a" * 63),
    ],
)
def test_0003_check_constraints_reject(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None, sql: str
) -> None:
    with pytest.raises(IntegrityError, match="check"):
        _exec(db_engine, sql)


def test_0003_bad_verdict_rejected(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    _exec(db_engine, _artifact_sql())
    with pytest.raises(IntegrityError, match="check"):
        _exec(db_engine, _verification_sql(verdict="PROBABLY"))


def test_0003_cross_project_references_rejected(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    for sql in (_analysis_sql(project=PB), _artifact_sql(project=PB)):
        with pytest.raises(IntegrityError, match="foreign key"):
            _exec(db_engine, sql)
    _exec(db_engine, _artifact_sql())
    with pytest.raises(IntegrityError, match="foreign key"):
        _exec(db_engine, _verification_sql(project=PB))


def test_0003_trace_delete_cascades(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    _exec(db_engine, _analysis_sql(), _artifact_sql(), _verification_sql())
    _exec(db_engine, f"DELETE FROM traces WHERE id = '{TR}'")

    async def counts(conn: AsyncConnection) -> list[int]:
        return [
            (await conn.execute(text(f"SELECT count(*) FROM {t}"))).scalar_one()  # noqa: S608
            for t in sorted(NEW_TABLES)
        ]

    assert _run(db_engine, counts) == [0, 0, 0]


def test_0003_downgrade_to_0002_and_upgrade_again(
    alembic_cfg: Config, db_engine: AsyncEngine
) -> None:
    command.downgrade(alembic_cfg, REV_0002)
    tables, idx, cons = _run(db_engine, _names)
    assert NEW_TABLES.isdisjoint(tables) and NEW_INDEXES.isdisjoint(idx)
    assert "uq_incidents_project_id_id" not in cons
    command.upgrade(alembic_cfg, "head")
    tables, _, _ = _run(db_engine, _names)
    assert NEW_TABLES <= tables


# --- Migration 0004_invariant_artifacts (business-invariant-engine R5.6, 9.4)

REV_0003 = "0003_verification"
CHECK_NAME = "test_artifacts_invariant_id_check"


async def _invariant_check(conn: AsyncConnection) -> str:
    row = await conn.execute(
        text(
            "SELECT pg_get_constraintdef(oid) FROM pg_constraint "
            "WHERE conrelid = 'test_artifacts'::regclass AND conname = :n"
        ),
        {"n": CHECK_NAME},
    )
    return str(row.scalar_one())


def test_0004_accepts_checkout_debits_once(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    _exec(db_engine, _artifact_sql(invariant="checkout_debits_once"))
    assert "checkout_debits_once" in _run(db_engine, _invariant_check)


def test_0004_rejects_other_invariant(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    with pytest.raises(IntegrityError, match=CHECK_NAME):
        _exec(db_engine, _artifact_sql(invariant="checkout_debits_twice"))


def test_0004_downgrade_to_0003_and_upgrade_again(
    alembic_cfg: Config, db_engine: AsyncEngine, incident_a: None
) -> None:
    command.downgrade(alembic_cfg, REV_0003)
    check = _run(db_engine, _invariant_check)
    assert "checkout_debits_once" not in check
    assert "failed_checkout_keeps_balance" in check
    with pytest.raises(IntegrityError, match=CHECK_NAME):
        _exec(db_engine, _artifact_sql(invariant="checkout_debits_once"))
    _exec(db_engine, _artifact_sql())  # the original invariant still passes
    command.upgrade(alembic_cfg, "head")
    assert "checkout_debits_once" in _run(db_engine, _invariant_check)
