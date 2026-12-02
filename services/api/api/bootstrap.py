"""Startup provisioning of the one local project (R11.10, R11.11)."""

import logging

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.config import Settings
from api.keys import KEY_PREFIX, hash_key

log = logging.getLogger(__name__)

_UPSERT = text(
    "INSERT INTO projects (id, name, key_hash) "
    "VALUES (gen_random_uuid(), :name, :key_hash) "
    "ON CONFLICT (key_hash) DO UPDATE SET name = EXCLUDED.name"
)


class BootstrapError(RuntimeError):
    """Raised to refuse startup; the message never contains the key or its hash."""


def validate_bootstrap_key(settings: Settings) -> None:
    key = settings.bootstrap_project_key
    if key is not None and not key.get_secret_value().startswith(KEY_PREFIX):
        log.error("BLACKBOX_BOOTSTRAP_PROJECT_KEY must start with %r", KEY_PREFIX)
        raise BootstrapError(
            f"BLACKBOX_BOOTSTRAP_PROJECT_KEY must start with {KEY_PREFIX!r}"
        )


async def bootstrap_project(
    settings: Settings, sessionmaker: async_sessionmaker[AsyncSession]
) -> None:
    """Upsert the bootstrap project when both env vars are set; else do nothing."""
    validate_bootstrap_key(settings)
    key, name = settings.bootstrap_project_key, settings.bootstrap_project_name
    if key is None or not name:
        return
    try:
        async with sessionmaker() as session, session.begin():
            await session.execute(
                _UPSERT, {"name": name, "key_hash": hash_key(key.get_secret_value())}
            )
    except IntegrityError:
        # The DB error text carries the bound key_hash; never surface it.
        log.error("bootstrap project name exists with a different key")
        raise BootstrapError(
            "BLACKBOX_BOOTSTRAP_PROJECT_NAME already exists with a different key"
        ) from None
    log.info("bootstrap project upserted")
