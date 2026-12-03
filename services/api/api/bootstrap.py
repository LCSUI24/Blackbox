"""Startup provisioning of the one local project (R11.10, R11.11, Req 1.2-1.3)."""

import logging

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.config import Settings
from api.keys import KEY_PREFIX, READ_KEY_PREFIX, hash_key

log = logging.getLogger(__name__)

# The environment is the source of truth: read key and demo flag follow it each start.
_UPSERT = text(
    "INSERT INTO projects (id, name, key_hash, read_key_hash, is_demo) "
    "VALUES (gen_random_uuid(), :name, :key_hash, :read_key_hash, :is_demo) "
    "ON CONFLICT (key_hash) DO UPDATE SET name = EXCLUDED.name, "
    "read_key_hash = EXCLUDED.read_key_hash, is_demo = EXCLUDED.is_demo"
)


class BootstrapError(RuntimeError):
    """Raised to refuse startup; the message never contains a key or its hash."""


def _refuse(message: str) -> BootstrapError:
    log.error("%s", message)
    return BootstrapError(message)


def validate_bootstrap_key(settings: Settings) -> None:
    key = settings.bootstrap_project_key
    if key is not None and not key.get_secret_value().startswith(KEY_PREFIX):
        raise _refuse(f"BLACKBOX_BOOTSTRAP_PROJECT_KEY must start with {KEY_PREFIX!r}")
    read_key = settings.bootstrap_read_key
    if read_key is None:
        return
    if not read_key.get_secret_value().startswith(READ_KEY_PREFIX):
        raise _refuse(
            f"BLACKBOX_BOOTSTRAP_READ_KEY must start with {READ_KEY_PREFIX!r}"
        )
    if key is None:
        raise _refuse(
            "BLACKBOX_BOOTSTRAP_READ_KEY requires BLACKBOX_BOOTSTRAP_PROJECT_KEY"
        )
    if read_key.get_secret_value() == key.get_secret_value():
        raise _refuse(
            "BLACKBOX_BOOTSTRAP_READ_KEY must differ from "
            "BLACKBOX_BOOTSTRAP_PROJECT_KEY"
        )


async def bootstrap_project(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Upsert the bootstrap project when key and name are set; else do nothing."""
    validate_bootstrap_key(settings)
    key, name = settings.bootstrap_project_key, settings.bootstrap_project_name
    if key is None or not name:
        return
    read_key = settings.bootstrap_read_key
    params = {
        "name": name,
        "key_hash": hash_key(key.get_secret_value()),
        "read_key_hash": None
        if read_key is None
        else hash_key(read_key.get_secret_value()),
        "is_demo": settings.bootstrap_project_is_demo,
    }
    try:
        async with sessionmaker() as session, session.begin():
            await session.execute(_UPSERT, params)
    except IntegrityError:
        # The DB error text carries the bound hashes; never surface it.
        raise _refuse("bootstrap project conflicts with an existing project") from None
    log.info("bootstrap project upserted")
