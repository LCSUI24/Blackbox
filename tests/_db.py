"""Shared PostgreSQL test helpers for the integration and property conftests."""

import asyncio
import os
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

ALEMBIC_INI = Path(__file__).resolve().parents[1] / "services" / "api" / "alembic.ini"


def make_engine(url: str) -> AsyncEngine:
    # NullPool: each asyncio.run() has a new loop; pooled connections can't cross it.
    return create_async_engine(url, poolclass=NullPool)


async def _ping(url: str) -> None:
    engine = make_engine(url)
    try:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


async def truncate_all(engine: AsyncEngine) -> None:
    async with engine.begin() as conn:
        names = (
            await conn.execute(
                text(
                    "SELECT tablename FROM pg_tables WHERE schemaname = 'public' "
                    "AND tablename <> 'alembic_version'"
                )
            )
        ).scalars()
        tables = ", ".join('"' + n.replace('"', '""') + '"' for n in names)
        if tables:
            await conn.execute(text(f"TRUNCATE {tables} RESTART IDENTITY CASCADE"))  # noqa: S608


def prepare_db(url: str) -> str:
    """Skip locally / fail in CI if unreachable, then run ``alembic upgrade head``."""
    try:
        asyncio.run(_ping(url))
    except Exception as exc:  # unreachable DB, bad credentials, missing driver
        reason = f"test PostgreSQL unreachable ({type(exc).__name__})"
        if os.environ.get("CI") == "true":
            pytest.fail(reason)
        pytest.skip(
            reason + "; start blackbox-test-pg or set BLACKBOX_TEST_DATABASE_URL"
        )

    from alembic import command
    from alembic.config import Config

    cfg = Config(str(ALEMBIC_INI))
    cfg.set_main_option("script_location", str(ALEMBIC_INI.parent / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(cfg, "head")
    return url
