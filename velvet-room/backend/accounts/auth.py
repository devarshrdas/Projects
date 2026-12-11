from uuid import UUID

import httpx
from fastapi import HTTPException

from backend.settings import Settings


async def verified_user(settings: Settings, authorization: str | None) -> UUID:
    if not settings.auth_url or not settings.auth_key:
        raise HTTPException(503, "Sign-in is unavailable until Supabase Auth is configured.")
    scheme, _, token = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not token or len(token) > 8192:
        raise HTTPException(401, "Sign in to continue.", headers={"WWW-Authenticate": "Bearer"})
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            response = await client.get(
                f"{settings.auth_url.rstrip('/')}/auth/v1/user",
                headers={"apikey": settings.auth_key, "Authorization": f"Bearer {token}"},
            )
        if response.status_code in {400, 401, 403}:
            raise HTTPException(401, "Your session expired. Sign in again.")
        response.raise_for_status()
        user = response.json()
        if user.get("is_anonymous"):
            raise HTTPException(403, "Use a permanent account to continue.")
        return UUID(user["id"])
    except (httpx.HTTPError, ValueError, TypeError, AttributeError, KeyError) as exc:
        raise HTTPException(503, "Sign-in verification is temporarily unavailable.") from exc
