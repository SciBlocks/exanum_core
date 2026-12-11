from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import httpx
from fastapi import Depends, HTTPException, Request, status
from jose import jwt
from pydantic import BaseModel

from platform_backend.core.config import Settings, get_settings


class AuthenticatedUser(BaseModel):
    user_id: str
    email: str | None = None
    name: str | None = None
    roles: list[str] = []


class AuthBackend(ABC):
    @abstractmethod
    async def verify(self, token: str) -> AuthenticatedUser: ...

    @abstractmethod
    def issue_dev_token(self) -> str | None:
        """Dev-only helper. Real backends return None."""


class MockAuthBackend(AuthBackend):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    async def verify(self, token: str) -> AuthenticatedUser:
        try:
            payload = jwt.decode(
                token,
                self._settings.mock_secret,
                algorithms=["HS256"],
                audience="bigdft-platform-dev",
            )
        except Exception as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
        return AuthenticatedUser(
            user_id=payload["sub"],
            email=payload.get("email"),
            name=payload.get("name"),
            roles=payload.get("roles", []),
        )

    def issue_dev_token(self) -> str:
        now = datetime.now(timezone.utc)
        payload = {
            "sub": self._settings.mock_user_id,
            "email": f"{self._settings.mock_user_id}@example.local",
            "name": self._settings.mock_user_id,
            "aud": "bigdft-platform-dev",
            "iat": int(now.timestamp()),
            "exp": int((now + timedelta(hours=12)).timestamp()),
            "roles": ["numerician"],
        }
        return jwt.encode(payload, self._settings.mock_secret, algorithm="HS256")


class KeycloakAuthBackend(AuthBackend):
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._jwks: dict | None = None

    async def _get_jwks(self) -> dict:
        if self._jwks is None:
            async with httpx.AsyncClient(timeout=5.0) as client:
                r = await client.get(f"{self._settings.keycloak_issuer}/protocol/openid-connect/certs")
                r.raise_for_status()
                self._jwks = r.json()
        return self._jwks

    async def verify(self, token: str) -> AuthenticatedUser:
        jwks = await self._get_jwks()
        try:
            payload = jwt.decode(
                token,
                jwks,
                algorithms=["RS256"],
                audience=self._settings.keycloak_audience,
                issuer=self._settings.keycloak_issuer,
            )
        except Exception as exc:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc
        return AuthenticatedUser(
            user_id=payload["sub"],
            email=payload.get("email"),
            name=payload.get("preferred_username"),
            roles=payload.get("realm_access", {}).get("roles", []),
        )

    def issue_dev_token(self) -> None:
        return None


@lru_cache
def get_auth_backend() -> AuthBackend:
    settings = get_settings()
    if settings.auth_mode == "keycloak":
        return KeycloakAuthBackend(settings)
    return MockAuthBackend(settings)


async def require_user(
    request: Request,
    backend: AuthBackend = Depends(get_auth_backend),
) -> AuthenticatedUser:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    return await backend.verify(header[7:])
