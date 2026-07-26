from __future__ import annotations

import base64
import hashlib
import json
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
from pydantic import BaseModel

from .config import Settings
from .errors import AuthError, parse_fault


def generate_code_verifier() -> str:
    return base64.urlsafe_b64encode(secrets.token_bytes(48)).rstrip(b"=").decode("ascii")


def code_challenge_for(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


class PKCEChallenge(BaseModel):
    verifier: str
    challenge: str
    method: str = "S256"

    @classmethod
    def create(cls) -> "PKCEChallenge":
        verifier = generate_code_verifier()
        return cls(verifier=verifier, challenge=code_challenge_for(verifier))


class TokenSet(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_at: float = 0.0
    refresh_expires_at: float = 0.0
    realm_id: str = ""
    scope: str = ""

    @classmethod
    def from_response(
        cls,
        payload: dict[str, Any],
        *,
        realm_id: str,
        now: float,
        previous: "TokenSet | None" = None,
    ) -> "TokenSet":
        expires_in = float(payload.get("expires_in", 3600))
        refresh_expires_in = float(payload.get("x_refresh_token_expires_in", 8726400))
        refresh_token = payload.get("refresh_token") or (previous.refresh_token if previous else "")
        return cls(
            access_token=payload["access_token"],
            refresh_token=refresh_token,
            token_type=payload.get("token_type", "bearer"),
            expires_at=now + expires_in,
            refresh_expires_at=now + refresh_expires_in,
            realm_id=realm_id or (previous.realm_id if previous else ""),
            scope=payload.get("scope", previous.scope if previous else ""),
        )

    def is_access_expired(self, now: float, leeway: float) -> bool:
        return now >= (self.expires_at - leeway)

    def is_refresh_expired(self, now: float) -> bool:
        return now >= self.refresh_expires_at


class TokenStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> TokenSet | None:
        if not self.path.exists():
            return None
        data = json.loads(self.path.read_text(encoding="utf-8"))
        return TokenSet.model_validate(data)

    def save(self, tokens: TokenSet) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(tokens.model_dump_json(indent=2), encoding="utf-8")
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def clear(self) -> None:
        if self.path.exists():
            self.path.unlink()


class OAuthClient:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        clock=time.time,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._clock = clock

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=self._transport, timeout=30.0)

    def build_authorization_url(self, *, state: str, challenge: PKCEChallenge) -> str:
        params = {
            "client_id": self.settings.client_id,
            "response_type": "code",
            "scope": self.settings.scopes,
            "redirect_uri": self.settings.redirect_uri,
            "state": state,
            "code_challenge": challenge.challenge,
            "code_challenge_method": challenge.method,
        }
        return f"{self.settings.endpoints['authorization_endpoint']}?{urlencode(params)}"

    async def _post_token(self, form: dict[str, str]) -> dict[str, Any]:
        auth = httpx.BasicAuth(self.settings.client_id, self.settings.client_secret)
        async with self._client() as client:
            response = await client.post(
                self.settings.endpoints["token_endpoint"],
                data=form,
                headers={"Accept": "application/json"},
                auth=auth,
            )
        try:
            body = response.json()
        except ValueError:
            body = {"error": "invalid_response", "error_description": response.text}
        if response.status_code >= 400:
            error = parse_fault(response.status_code, body)
            raise AuthError(
                error.message,
                status=error.status,
                code=error.code,
                detail=error.detail,
                retryable=error.retryable,
                raw=body,
            )
        return body

    async def exchange_code(self, *, code: str, verifier: str, realm_id: str) -> TokenSet:
        body = await self._post_token(
            {
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.settings.redirect_uri,
                "code_verifier": verifier,
            }
        )
        return TokenSet.from_response(body, realm_id=realm_id, now=self._clock())

    async def refresh(self, tokens: TokenSet) -> TokenSet:
        body = await self._post_token(
            {
                "grant_type": "refresh_token",
                "refresh_token": tokens.refresh_token,
            }
        )
        return TokenSet.from_response(
            body, realm_id=tokens.realm_id, now=self._clock(), previous=tokens
        )

    async def revoke(self, token: str) -> None:
        auth = httpx.BasicAuth(self.settings.client_id, self.settings.client_secret)
        async with self._client() as client:
            response = await client.post(
                self.settings.endpoints["revocation_endpoint"],
                json={"token": token},
                auth=auth,
            )
        if response.status_code >= 400:
            raise AuthError("token revocation failed", status=response.status_code)


class AuthManager:
    def __init__(
        self,
        settings: Settings,
        *,
        store: TokenStore | None = None,
        oauth: OAuthClient | None = None,
        clock=time.time,
    ) -> None:
        self.settings = settings
        self.store = store or TokenStore(settings.token_path)
        self.oauth = oauth or OAuthClient(settings, clock=clock)
        self._clock = clock
        self._tokens: TokenSet | None = None

    def _current(self) -> TokenSet:
        if not self.settings.client_id or not self.settings.client_secret:
            raise AuthError(
                "QuickBooks credentials are not configured. Set QBO_CLIENT_ID and QBO_CLIENT_SECRET, "
                "then run the auth command to authorize the app.",
                status=401,
                code="401",
            )
        if self._tokens is None:
            self._tokens = self.store.load()
        if self._tokens is None:
            raise AuthError(
                "No stored QuickBooks tokens found. Run the auth command to authorize the app.",
                status=401,
                code="401",
            )
        return self._tokens

    def set_tokens(self, tokens: TokenSet) -> None:
        self._tokens = tokens
        self.store.save(tokens)

    async def access_token(self, *, force_refresh: bool = False) -> str:
        tokens = self._current()
        now = self._clock()
        if force_refresh or tokens.is_access_expired(now, self.settings.token_refresh_leeway_seconds):
            if tokens.is_refresh_expired(now):
                raise AuthError(
                    "Refresh token has expired. Re-run the auth command to re-authorize.",
                    status=401,
                    code="401",
                )
            tokens = await self.oauth.refresh(tokens)
            self.set_tokens(tokens)
        return tokens.access_token

    @property
    def realm_id(self) -> str:
        if self.settings.realm_id:
            return self.settings.realm_id
        tokens = self._current()
        return tokens.realm_id
