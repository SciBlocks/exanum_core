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
    #: The client the token was issued to (`azp`): the page, or a daemon.
    client: str | None = None
    #: When the token expires (`exp`, epoch seconds).
    expires_at: int | None = None


class AuthBackend(ABC):
    @abstractmethod
    async def verify(self, token: str) -> AuthenticatedUser: ...

    @abstractmethod
    def issue_dev_token(self, client: str | None = None) -> str | None:
        """Dev-only helper. Real backends return None. *client* sets `azp`."""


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
            client=payload.get("azp"),
            expires_at=payload.get("exp"),
        )

    def issue_dev_token(self, client: str | None = None) -> str:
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
        if client:
            payload["azp"] = client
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
        if not payload.get("sub"):
            # A Keycloak 25 client without the `basic` scope issues valid,
            # signed tokens with no subject — nobody to serve, and every store
            # is keyed by it.
            raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                                f"token from {payload.get('azp')!r} carries no `sub`: "
                                "give that client the `basic` client scope")
        return AuthenticatedUser(
            user_id=payload["sub"],
            email=payload.get("email"),
            name=payload.get("preferred_username"),
            roles=payload.get("realm_access", {}).get("roles", []),
            client=payload.get("azp"),
            expires_at=payload.get("exp"),
        )

    def issue_dev_token(self, client: str | None = None) -> None:
        return None


@lru_cache
def get_auth_backend() -> AuthBackend:
    settings = get_settings()
    if settings.auth_mode == "keycloak":
        return KeycloakAuthBackend(settings)
    return MockAuthBackend(settings)


#: The cookie an iframe carries instead of an Authorization header (panels.py).
PANEL_COOKIE = "bigdft_panel_token"


# ── Whose token: the page's or a daemon's (documentation/security, R11) ──────
#
# A daemon's token opens the relay and nothing else; the page's token opens
# everything but the relay. Before this split, ANY valid token of a user —
# one lifted from a tab's sessionStorage, or the panel cookie — could connect
# a daemon in that user's name and be sent every request their browser made.
# Keycloak names the client a token was issued to in `azp`; the mock backend
# writes the same claim when asked for a daemon's token.

def is_daemon_token(user: AuthenticatedUser, settings: Settings | None = None) -> bool:
    settings = settings or get_settings()
    return user.client == settings.keycloak_daemon_client_id


def refuse_daemon_token(user: AuthenticatedUser) -> AuthenticatedUser:
    """For every route a browser calls: a daemon's token is not a browser's."""
    if is_daemon_token(user):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "a daemon's token opens the relay only, not the page's routes")
    return user


def daemon_owner() -> AuthenticatedUser | None:
    """In a daemon, the one user it serves; None in any other role.

    A daemon's app is reached only through the relay, which authenticated the
    browser on the server and names the user in every frame — and the daemon
    refuses a frame naming anybody else (exanum_daemon.client). There is no
    token to check here: the relay does not forward the browser's credentials.
    """
    settings = get_settings()
    if settings.role != "daemon":
        return None
    if not settings.daemon_user:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE,
                            "daemon role without an owner (PLATFORM_DAEMON_USER)")
    return AuthenticatedUser(user_id=settings.daemon_user)


async def require_user(
    request: Request,
    backend: AuthBackend = Depends(get_auth_backend),
) -> AuthenticatedUser:
    owner = daemon_owner()
    if owner is not None:
        return owner
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("bearer "):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "missing bearer token")
    return refuse_daemon_token(await backend.verify(header[7:]))
