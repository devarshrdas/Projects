import asyncio
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException

from backend.accounts.auth import verified_user
from backend.settings import Settings


def test_supabase_verifies_bearer_token_and_rejects_invalid_session(monkeypatch) -> None:
    user_id = uuid4()
    settings = Settings(auth_url="https://example.supabase.co", auth_key="publishable")
    client = httpx.AsyncClient

    def auth_server(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/auth/v1/user"
        assert request.headers["apikey"] == "publishable"
        if request.headers["authorization"] == "Bearer valid":
            return httpx.Response(200, json={"id": str(user_id)})
        return httpx.Response(401)

    monkeypatch.setattr(
        "backend.accounts.auth.httpx.AsyncClient",
        lambda **options: client(transport=httpx.MockTransport(auth_server), **options),
    )
    assert asyncio.run(verified_user(settings, "Bearer valid")) == user_id
    with pytest.raises(HTTPException) as invalid:
        asyncio.run(verified_user(settings, "Bearer expired"))
    assert invalid.value.status_code == 401
