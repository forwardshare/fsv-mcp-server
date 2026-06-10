"""Shared pytest fixtures. DB-touching tests should override get_session."""

import os
from collections.abc import AsyncIterator

# Default env so settings can load without a real .env during tests.
os.environ.setdefault(
    "DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/fsv_mcp_server_test"
)
os.environ.setdefault("SECRET_KEY", "test-secret-key-do-not-use-in-prod")

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest_asyncio.fixture
async def client() -> AsyncIterator[AsyncClient]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        yield ac
