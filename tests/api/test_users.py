"""Example test — verifies the app boots and /healthz responds.

DB-backed tests (create/login/me) should override `get_session` to point
at a test DB or in-memory fake. Left as a follow-up — this file proves
the harness wiring works.
"""

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_healthz(client: AsyncClient) -> None:
    resp = await client.get("/healthz")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


@pytest.mark.asyncio
async def test_users_requires_auth(client: AsyncClient) -> None:
    # /me is protected by get_current_user — no token should yield 401.
    resp = await client.get("/api/v1/users/me")
    assert resp.status_code == 401
