"""Bearer project-key auth (R11.2, R11.3). Never logs the token or its hash."""

import hmac
from uuid import UUID

from fastapi import Request
from sqlalchemy import Column, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from api.errors import ApiError
from api.keys import hash_key
from api.tables import projects


def _unauthorized() -> ApiError:
    return ApiError(
        401,
        "unauthorized",
        "Missing or invalid project key",
        headers={"WWW-Authenticate": "Bearer"},
    )


async def _project_for(request: Request, column: Column[str]) -> UUID:
    """Return the project_id whose ``column`` holds SHA-256 of the bearer key, else 401.

    A NULL column never equals a hash, so a project without that key is unreachable.
    """
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    key_hash = hash_key(token)
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        row = (
            await session.execute(
                select(projects.c.id, column.label("h")).where(column == key_hash)
            )
        ).first()
    if row is None or not hmac.compare_digest(row.h, key_hash):
        raise _unauthorized()
    project_id: UUID = row.id
    return project_id


async def require_project(request: Request) -> UUID:
    """FastAPI dependency for the Collector: project owning the ingestion key."""
    return await _project_for(request, projects.c.key_hash)


async def require_reader(request: Request) -> UUID:
    """FastAPI dependency for the Read API: project owning the read key."""
    return await _project_for(request, projects.c.read_key_hash)
