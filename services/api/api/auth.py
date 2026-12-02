"""Bearer project-key auth (R11.2, R11.3). Never logs the token or its hash."""

import hmac
from uuid import UUID

from fastapi import Request
from sqlalchemy import select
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


async def require_project(request: Request) -> UUID:
    """FastAPI dependency: return the project_id owning the bearer key, else 401."""
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    token = token.strip()
    if scheme.lower() != "bearer" or not token:
        raise _unauthorized()
    key_hash = hash_key(token)
    sessionmaker: async_sessionmaker[AsyncSession] = request.app.state.sessionmaker
    async with sessionmaker() as session:
        row = (
            await session.execute(
                select(projects.c.id, projects.c.key_hash).where(
                    projects.c.key_hash == key_hash
                )
            )
        ).first()
    if row is None or not hmac.compare_digest(row.key_hash, key_hash):
        raise _unauthorized()
    project_id: UUID = row.id
    return project_id
