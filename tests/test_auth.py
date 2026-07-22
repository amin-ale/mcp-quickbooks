from __future__ import annotations

import pytest

from mcp_quickbooks.auth import (
    AuthManager,
    OAuthClient,
    PKCEChallenge,
    TokenSet,
    TokenStore,
    code_challenge_for,
)
from mcp_quickbooks.errors import AuthError


def test_pkce_challenge_matches_verifier():
    challenge = PKCEChallenge.create()
    assert challenge.method == "S256"
    assert code_challenge_for(challenge.verifier) == challenge.challenge
    assert "=" not in challenge.challenge


def test_authorization_url_contains_pkce_and_scopes(settings, fake):
    oauth = OAuthClient(settings, transport=fake.transport)
    challenge = PKCEChallenge.create()
    url = oauth.build_authorization_url(state="xyz", challenge=challenge)
    assert "code_challenge=" in url
    assert "code_challenge_method=S256" in url
    assert "response_type=code" in url
    assert "com.intuit.quickbooks.accounting" in url
    assert "state=xyz" in url


async def test_exchange_code_stores_tokens(settings, fake, clock):
    oauth = OAuthClient(settings, transport=fake.transport, clock=clock)
    tokens = await oauth.exchange_code(code="auth-code", verifier="v", realm_id=fake.realm_id)
    assert tokens.access_token == fake.access_token
    assert tokens.refresh_token == fake.refresh_token
    assert tokens.realm_id == fake.realm_id
    assert tokens.expires_at == clock() + 3600


async def test_exchange_code_rejects_bad_code(settings, fake, clock):
    oauth = OAuthClient(settings, transport=fake.transport, clock=clock)
    with pytest.raises(AuthError) as exc:
        await oauth.exchange_code(code="bad-code", verifier="v", realm_id=fake.realm_id)
    assert exc.value.status == 400


async def test_token_store_roundtrip(tmp_path):
    store = TokenStore(tmp_path / "t.json")
    tokens = TokenSet(access_token="a", refresh_token="r", realm_id="9", expires_at=1.0, refresh_expires_at=2.0)
    store.save(tokens)
    loaded = store.load()
    assert loaded.access_token == "a"
    assert loaded.realm_id == "9"
    store.clear()
    assert store.load() is None


async def test_access_token_refreshes_when_expired(settings, fake, clock):
    store = TokenStore(settings.token_path)
    oauth = OAuthClient(settings, transport=fake.transport, clock=clock)
    manager = AuthManager(settings, store=store, oauth=oauth, clock=clock)
    manager.set_tokens(
        TokenSet(
            access_token="stale",
            refresh_token=fake.refresh_token,
            expires_at=clock() + 10,
            refresh_expires_at=clock() + 8726400,
            realm_id=fake.realm_id,
        )
    )
    token = await manager.access_token()
    assert token == fake.access_token
    assert store.load().access_token == fake.access_token


async def test_access_token_errors_when_refresh_expired(settings, fake, clock):
    store = TokenStore(settings.token_path)
    manager = AuthManager(settings, store=store, clock=clock)
    manager.set_tokens(
        TokenSet(
            access_token="stale",
            refresh_token="r",
            expires_at=clock() - 10,
            refresh_expires_at=clock() - 1,
            realm_id=fake.realm_id,
        )
    )
    with pytest.raises(AuthError):
        await manager.access_token()


async def test_missing_tokens_raise_actionable_error(settings, clock):
    manager = AuthManager(settings, store=TokenStore(settings.token_path), clock=clock)
    with pytest.raises(AuthError) as exc:
        await manager.access_token()
    assert "auth" in str(exc.value).lower()
